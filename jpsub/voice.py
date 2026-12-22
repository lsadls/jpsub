"""朗读视频的时间轴生成:按音量变化切出语音段落。

逐帧取 RMS 音量,聚合成小窗口;自适应阈值(默认 Otsu)区分语音与底噪/BGM,
静音持续 >= min_silence 才算段落间隔,段两侧留 pad 缓冲。产出与 OCR 流水线
一致的 screens.json(text 留空,由用户在 edit 里填原文)。

另提供按屏窗口的局部语音对齐(工作流自动调用):把每屏子项时间贴到窗内
语音语段上,不越屏窗、不重叠、不猜 BGM 内子项。程序零网络。
"""

from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
from pathlib import Path

from . import handoff
from .segment import Segment
from .settings import binary

_WINDOW = 0.25  # 音量统计窗口秒数
_FRAME_DT = 0.02322  # ffmpeg 音频帧默认间隔(秒)
_FRAME_RE = re.compile(r"frame:\S+\s+pts:\S+\s+pts_time:(\d+(?:\.\d+)?)")
_RMS_RE = re.compile(r"lavfi\.astats\.Overall\.RMS_level=(-?\d+(?:\.\d+)?|-inf)")
_CLAUSE_RE = re.compile(r"[、，,:：…‥・]+")
_UNCERTAIN_RE = re.compile(r"[…‥]|・{2,}|。{2,}")
_QUIET_DB = -85.0  # 数字静音阈值:低于它的帧不算语音
_MIN_PAUSE = 0.10  # 静音持续这么久才算停顿(秒):数字静音素材,静音是真空档
_MIN_PAUSE_NOISY = (
    0.30  # 带底噪素材(自适应阈值)的停顿:语音内弱音也低于阈值,0.10 会把一句切碎
)
_DIGITAL_SILENCE_RATIO = 0.03  # 连续数字静音总时长占全片 >= 此比例才当数字静音素材
_BGM_DB = -60.0  # 连续高于它的区间当 BGM 底噪
_BGM_MIN_LEN = 8.0  # 连续这么久才认 BGM(秒)
_BGM_RATIO_MAX = 0.30  # BGM 覆盖占全片 >= 此比例就改走自适应阈值(素材主体有底噪)
_ALIGN_ROUNDS = 4  # 语速比例 c 的自估迭代轮数
_ALIGN_CAP = 1.5  # 单条匹配代价封顶,避免离群时长主导 DP
_ALIGN_SPAN_MAX = 4  # 一个分句最多跨几个相邻语段(1:k 匹配)
_ALIGN_SPAN_PEN = 0.15  # 1:k 每多跨一个语段的代价:跨掉的是停顿,别跨太远
_ALIGN_GAP_PEN = 0.12  # 1:k 跨进语段间停顿的代价(每秒):别把长静音吞进一句里
_ALIGN_SPEECH_FLOOR = 0.25  # 匹配到的真实语音时长下限 = 此比例 x 文本预期时长(c x mora)
_ALIGN_DROP = 2.0  # 丢弃一个分句的代价:必须 > _ALIGN_CAP,否则长句宁丢不配
_ALIGN_DUR_RATIO = 0.5  # 子项时长下限 = 此比例 x 文本预期时长(c x mora)
_ALIGN_BLIP = 0.1  # 短于此秒数的语段是底噪碎音(不到一个 mora),收尾时丢了不算损失
_ALIGN_PAD = 0.0  # 对齐后子项前后余量(秒):0 = 关闭,不扩时间,直接用作对齐结果


def rms_frames(video: Path) -> list[tuple[float, float]]:
    """逐帧输出 (时间, RMS dB)。用 astats+ametadata 打到 stdout 再解析。

    不用 -ss/-t 做裁剪:-ss 在 -i 前会重置 pts(有无 -t 行为还不同),
    时间轴不可靠;全片解码很快,区间过滤交给调用方在 Python 里做。
    """
    cmd = [
        binary("ffmpeg"),
        "-hide_banner",
        "-nostats",
        "-i",
        str(video),
        "-vn",
        "-af",
        (
            "astats=metadata=1:reset=1,"
            "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-"
        ),
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    pts: float | None = None
    out: list[tuple[float, float]] = []
    for ln in proc.stdout.splitlines():
        m = _FRAME_RE.search(ln)
        if m:
            pts = float(m.group(1))
            continue
        m = _RMS_RE.search(ln)
        if m and pts is not None:
            v = m.group(1)
            out.append((pts, float(v) if v != "-inf" else -90.0))
            pts = None
    if proc.returncode != 0:
        raise SystemExit(
            f"错误:ffmpeg 取音量失败(退出码 {proc.returncode}),检查视频音轨"
        )
    if not out:
        raise SystemExit("错误:没能从音频取到音量数据(astats 无输出),检查视频音轨")
    return out


def _auto_threshold(db_vals: list[float]) -> float:
    """自适应阈值:窗口音量按 dB 做 Otsu 二类分割(语音 vs 底噪/BGM),
    钳制到 [p05+2, p95-2];响度跨度大时再以 p95-10dB 保底,
    确保阈值高于 BGM 电平,语句间的 BGM 停顿也能切开。"""
    xs = sorted(db_vals)
    n = len(xs)

    def pct(p: float) -> float:
        return xs[min(n - 1, int(n * p))]

    p50, p95 = pct(0.50), pct(0.95)
    lo, hi = pct(0.05) + 2.0, p95 - 2.0
    if lo >= hi:  # 音量分布过窄:全程等响或全程静音,无法按音量分段
        raise SystemExit("错误:音量分布过窄,无法区分语音与静音;调 --noise 手动指定阈值")
    # Otsu:64 桶直方图上最大化类间方差
    bins = 64
    g0, g1 = min(xs), max(xs)
    width = (g1 - g0) / bins or 1.0
    hist = [0] * bins
    for v in xs:
        hist[min(bins - 1, int((v - g0) / width))] += 1
    total, wsum = (
        float(n),
        sum(v * (g0 + (i + 0.5) * width) for i, v in enumerate(hist)),
    )
    wb, sb, _wbs = 0.0, 0.0, 0.0
    best, best_t = -1.0, (lo + hi) / 2
    for i, c in enumerate(hist):
        wb += c
        if wb == 0:
            continue
        wf = total - wb
        if wf == 0:
            break
        sb += c * (g0 + (i + 0.5) * width)
        mb, mf = sb / wb, (wsum - sb) / wf
        between = wb * wf * (mb - mf) ** 2
        if between > best:
            best, best_t = between, g0 + (i + 1) * width
    th = min(max(best_t, lo), hi)
    if p95 - p50 > 4.0:  # 响度跨度大(有 BGM 垫底):阈值至少压到语音峰值下 10dB
        th = max(th, p95 - 10.0)
    return th


def detect_speech_segments(
    video: Path,
    *,
    noise: str | None = None,
    min_silence: float = 0.6,
    pad: float = 0.2,
    hyst: float = 10.0,
    start: float | None = None,
    end: float | None = None,
) -> list[Segment]:
    """返回语音段 [(start, end, "")]。

    noise: None=自适应阈值;否则固定阈值(如 '-30dB')。
    min_silence: 音量低于阈值持续这么久才算段落间隔;pad: 段两侧缓冲秒数。
    hyst: 滞回带宽 dB——进入语音用高阈值 th,退到 th-hyst 以下才算静音开始。
        朗读音量起伏(软音节)常低于全局阈值十几个 dB,单阈值会把一句话切碎;
        滞回让语音一旦确立就不因短暂变轻而丢失,只对持续深跌的真静音切分。
    start/end: 只处理该区间。
    """
    frames = rms_frames(video)
    if start is not None:  # 区间过滤:留 0.5s 余量给窗口聚合
        frames = [(t, db) for t, db in frames if t >= start - 0.5]
    if end is not None:
        frames = [(t, db) for t, db in frames if t <= end]
    t0 = start if start is not None else frames[0][0]  # 音轨可能晚于视频开头(如封面段)
    if end is None:
        end = frames[-1][0] + _WINDOW  # 最后一帧时间即音频末尾
    hi = end
    # 聚合到固定窗口:窗口内取线性功率平均,更接近听感
    by_win: dict[int, list[float]] = {}
    for t, db in frames:
        by_win.setdefault(int(t / _WINDOW), []).append(10 ** (db / 10))
    win_db = [
        (i * _WINDOW, 10 * math.log10(sum(v) / len(v)))
        for i, v in sorted(by_win.items())
    ]
    vals = [db for _, db in win_db]
    th = float(noise.lower().replace("db", "")) if noise else _auto_threshold(vals)
    th_lo = th - hyst
    print(f"音量阈值:{th:.1f} dB(滞回下限 {th_lo:.1f},{len(win_db)} 窗口 × {_WINDOW}s)")
    # 滞回状态机:db>=th 进入语音;语音期间跌到 th_lo 以下才开始计静音,
    # 静音持续 >= min_silence 才切分;[th_lo, th) 之间维持原状态
    sil_start: float | None = None
    cuts: list[tuple[float, float]] = []  # 静音区间 (起, 止)
    for t, db in win_db:
        if db >= th:
            if sil_start is not None:
                if t - sil_start >= min_silence:
                    cuts.append((sil_start, t))
                sil_start = None
        elif db < th_lo and sil_start is None:
            sil_start = t
    if sil_start is not None:  # 结尾静音
        cuts.append((sil_start, hi))
    # 语音 = [t0, hi] 减去静音区间
    segs: list[Segment] = []
    cur = t0
    for s, e in cuts:
        if s > cur:
            segs.append(Segment(start=cur, end=min(s, hi), text=""))
        cur = max(cur, e)
        if cur >= hi:
            break
    if cur < hi:
        segs.append(Segment(start=cur, end=hi, text=""))
    # pad 缓冲 + 相邻合并 + 过窄丢弃
    out: list[Segment] = []
    for seg in segs:
        s, e = seg.start - pad, seg.end + pad
        if e - s < 0.3:
            continue
        if out and s <= out[-1].end:
            out[-1].end = e
        else:
            out.append(Segment(start=max(s, t0), end=min(e, hi), text=""))
    return out


# ---- 按屏窗口局部对齐 ----
# 窗口 = 每屏自己的 [start, end](屏是整屏可见区间,权威)。每屏只在自己窗内找
# 语音:窗内数字静音隔出的语段;窗内各子项文本按停顿标点切成分句,用 DP 把
# 分句贴到窗内语段上。一个窗错只影响本屏,不外溢。比例因子 c 由全部 1:1 对
# 的中位比自估,无绝对语速参数。BGM 屏(窗内无数字静音 >= 8s)保持原时间不动。


def _frame_dt(frames: list[tuple[float, float]]) -> float:
    """相邻帧时间差的中位数(末帧 pts 抖动不污染);空/单帧用默认音频帧间隔。"""
    if len(frames) > 1:
        return statistics.median(
            frames[i + 1][0] - frames[i][0] for i in range(len(frames) - 1)
        )
    return _FRAME_DT


def utterances(
    frames: list[tuple[float, float]],
    quiet_db: float = _QUIET_DB,
    min_pause: float = _MIN_PAUSE,
) -> list[tuple[float, float]]:
    """数字静音 >= min_pause 才算停顿;停顿之间的非静音段是语段。"""
    dt = _frame_dt(frames)
    out: list[list[float]] = []
    for i, (t, db) in enumerate(frames):
        end = frames[i + 1][0] if i + 1 < len(frames) else t + dt
        if db <= quiet_db:
            continue
        if out and t - out[-1][1] < min_pause:
            out[-1][1] = end
        else:
            out.append([t, end])
    return [(a, b) for a, b in out]


def bgm_spans(
    frames: list[tuple[float, float]],
    quiet_db: float = _BGM_DB,
    min_len: float = _BGM_MIN_LEN,
) -> list[tuple[float, float]]:
    """连续高于 quiet_db 且不短于 min_len 的区间:窗内这样的一段当 BGM。"""
    dt = _frame_dt(frames)
    spans: list[list[float]] = []
    cur: list[float] | None = None
    for i, (t, db) in enumerate(frames):
        end = frames[i + 1][0] if i + 1 < len(frames) else t + dt
        if db <= quiet_db:
            cur = None
            continue
        if cur is None:
            cur = [t, end]
            spans.append(cur)
        else:
            cur[1] = end
    return [(a, b) for a, b in spans if b - a >= min_len]


def mora(text: str) -> float:
    """文本权重(近似 mora 数):小假名 0、长音 1、汉字 1.8、拉丁/数字 1。"""
    small = set("ゃゅょぁぃぅぇぉっ")
    n = 0.0
    for ch in text:
        o = ord(ch)
        if 0x3041 <= o <= 0x3096 or 0x30A1 <= o <= 0x30FA:
            n += 0 if ch in small else 1
        elif ch == "ー":
            n += 1
        elif 0x4E00 <= o <= 0x9FFF:
            n += 1.8
        elif 0x30 <= o <= 0x7A and ch.isalnum():
            n += 1.0  # 拉丁/数字:不给 0,否则该分句没有权重可用
    return n


def clauses(text: str) -> list[str]:
    """按停顿标点切分句;纯标点片段并回前一分句(开头纯标点丢弃)。"""
    out: list[str] = []
    for p in _CLAUSE_RE.split(text):
        if not re.search(r"[ぁ-んァ-ヶ一-龥A-Za-z0-9]", p):
            if out:
                out[-1] += p
            continue
        out.append(p)
    return out or [text]


def solve(
    cw: list[float],
    ut: list[tuple[float, float]],
    c: float,
    unsure: set[int],
    cap: float = _ALIGN_CAP,
) -> tuple[list[tuple[float, float] | None], list[float]]:
    """窗内:分句权重 cw ↔ 语段 ut。返回每个分句的 (start,end) 或 None。

    一个分句可跨 k 个相邻语段(1:k,最多 _ALIGN_SPAN_MAX 个,代价按 k 递增),
    跨掉的停顿算进它的时长:长句的语音被句中短停顿切成几段语段时仍能整句配上。
    丢弃分句的代价高于单条匹配封顶 cap,长分句不会被"丢了塞进小间隙"顶掉。
    """
    n, m = len(cw), len(ut)
    INF = float("inf")
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    bk: list[list[tuple | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0

    def cost(dur: float, w: float, speech: float, idx: int | None = None) -> float:
        # 不确定分句(省略号/拖长音等)文本权重不可靠,给固定低代价吸收时长偏差
        if idx is not None and idx in unsure:
            return 0.3
        if dur <= 0 or w <= 0:
            return cap
        # `dur` 是跨度(含中间停顿),`speech` 才是真实语音:整句只配到几段碎音时
        # 跨度可能刚好接近预期(实测 10.4 mora 的台词配到 3 个共 0.09 秒的碎音、
        # 跨度 1.02 秒 ≈ 预期 1.33 秒),所以再看一眼真实语音够不够
        if speech < _ALIGN_SPEECH_FLOOR * c * w:
            return cap
        return min(cap, abs(math.log(dur / (c * w))))

    for i in range(n + 1):
        for j in range(m + 1):
            v = dp[i][j]
            if v == INF:
                continue
            if j < m and v + 1.0 < dp[i][j + 1]:
                dp[i][j + 1] = v + 1.0
                bk[i][j + 1] = ("drop_u", i, j)
            if i < n and v + _ALIGN_DROP < dp[i + 1][j]:
                dp[i + 1][j] = v + _ALIGN_DROP
                bk[i + 1][j] = ("drop_c", i, j)
            if i < n and j < m:
                d = ut[j][1] - ut[j][0]
                for k in range(1, min(_ALIGN_SPAN_MAX, m - j) + 1):
                    dk = ut[j + k - 1][1] - ut[j][0]
                    sp = sum(ut[j + r][1] - ut[j + r][0] for r in range(k))
                    cc = (
                        v
                        + cost(dk, cw[i], sp, i)
                        + _ALIGN_SPAN_PEN * (k - 1)
                        + _ALIGN_GAP_PEN * (dk - sp)
                    )
                    if cc < dp[i + 1][j + k]:
                        dp[i + 1][j + k] = cc
                        bk[i + 1][j + k] = ("1:k", i, j, k)
                if i + 1 < n:
                    tag = i if (i in unsure or i + 1 in unsure) else None
                    tot = cw[i] + cw[i + 1]
                    d1 = d * (cw[i] / tot if tot > 0 else 0.5)
                    # 2:1 把一段语音劈成两半:每半也要够预期时长的下限,否则两句长台词
                    # 被压进同一个短语段(实测 26.2/15.4 mora 各得 0.05 s/mora)
                    if tag is not None or (
                        d1 >= _ALIGN_DUR_RATIO * c * cw[i]
                        and d - d1 >= _ALIGN_DUR_RATIO * c * cw[i + 1]
                    ):
                        cc = v + cost(d, tot, d, tag) + 0.6
                        if cc < dp[i + 2][j + 1]:
                            dp[i + 2][j + 1] = cc
                            bk[i + 2][j + 1] = ("2:1", i, j)
    # 收尾不免费丢语段:DP 里丢语段已按 drop_u 的 1.0 计价,原先只取 min over j
    # 等于把剩余语段白丢——最后一句只配前半段、后面整段真实语音没人认领,
    # 前面的分句被挤得整体错位一位(实测 21 屏)。尾部的底噪碎音(< _ALIGN_BLIP
    # 秒)例外:不到一个 mora,丢了不算损失,否则最后一句会把 23 毫秒碎音也吞进去。
    bj = min(
        range(m + 1),
        key=lambda j: (
            dp[n][j]
            + sum(
                0.0 if ut[r][1] - ut[r][0] < _ALIGN_BLIP else 1.0 for r in range(j, m)
            )
        ),
    )
    i, j = n, bj
    ops = []
    while i or j:
        t = bk[i][j]
        if t is None:
            break
        ops.append(t)
        i, j = t[1], t[2]
    ops.reverse()
    spans: list[tuple[float, float] | None] = [None] * n
    for t in ops:
        kind, i2, j2 = t[0], t[1], t[2]
        if kind == "1:k":
            spans[i2] = (ut[j2][0], ut[j2 + t[3] - 1][1])
        elif kind == "2:1":
            a, b = ut[j2]
            tot = cw[i2] + cw[i2 + 1]
            mid = a + (b - a) * (cw[i2] / tot if tot > 0 else 0.5)
            spans[i2], spans[i2 + 1] = (a, mid), (mid, b)
    ratios = [
        (spans[k][1] - spans[k][0]) / cw[k]
        for k in range(n)
        if spans[k] and k not in unsure and cw[k] > 0
    ]
    return spans, ratios


def violations(
    screens: list[handoff.Screen],
    result: dict[tuple[int, int], tuple[float, float]],
) -> list[str]:
    """写回前不变量:不越屏窗、时长够、同屏按序不重叠。

    不在这里比"时长 vs 文本预期":DP 在语段有限时会给出偏短的匹配(实测某条 6 项
    只有预期的 0.4~0.5 倍),拿它一票否决等于整条不写回。预期时长只在 _fill_gaps
    里卡"硬塞进语气停顿"的填缝。
    """
    bad: list[str] = []
    eps = 1e-3
    for si, sc in enumerate(screens):
        prev_end: float | None = None
        for k, s in enumerate(sc.segments):
            a, b = result.get((si, k), (s.start, s.end))
            if a < sc.start - eps or b > sc.end + eps:
                bad.append(
                    f"屏{si}#{k} {a:.3f}-{b:.3f} 越出屏窗 {sc.start:.3f}-{sc.end:.3f}"
                )
            if b - a < 0.05:
                bad.append(f"屏{si}#{k} 时长 {b - a:.3f} 过短")
            if prev_end is not None and a < prev_end - eps:
                bad.append(f"屏{si}#{k} 起点 {a:.3f} 早于前项终点 {prev_end:.3f}")
            prev_end = b
    return bad


def _quiet_threshold(frames: list[tuple[float, float]]) -> tuple[float, bool]:
    """对齐用的静音分界与是否启用 BGM 判据。

    素材里有成段的数字静音(连续 <= _QUIET_DB 且 >= _MIN_PAUSE,如 TTS/数字静音的
    动画)时用 -85dB 并启用 BGM 判据(与原判据一致);否则(真人录音、全程带底噪)用
    Otsu 自适应阈值且不启用 BGM 判据——否则整片连续高能量会被当成 BGM,对齐永远
    不写回。

    判据看数字静音的**占比**而不是"有没有":零星几帧 <= -85dB(编码/淡入淡出的偶发,
    实测某条 40822 帧里 81 帧 = 0.2%)会把整片锁死在 -85dB,utterances 于是并成
    整片一两个语段、全落在 BGM 段内,speech 为空,对齐永远不写回。
    还要看 BGM 覆盖:数字静音占比够但 BGM 垫底占了 >= 30% 时也改走自适应阈值——-85dB
    下 BGM 段整段算语音切不开,只能靠 BGM 判据整段不猜(实测某条 57% 时间被判 BGM,
    108/194 子项保持原时间;改走自适应阈值后 183 子项对齐、语音帧占比 0.54→0.72)。
    音量分布过窄(全程等响/全静音,Otsu 抛错)时回退 -85dB(整片一个语段)。
    """
    if (
        _digital_silence_ratio(frames) >= _DIGITAL_SILENCE_RATIO
        and _bgm_ratio(frames) < _BGM_RATIO_MAX
    ):
        return _QUIET_DB, True
    try:
        return _auto_threshold([db for _, db in frames]), False
    except SystemExit:
        return _QUIET_DB, False


def _digital_silence_ratio(frames: list[tuple[float, float]]) -> float:
    """成段数字静音(连续 <= _QUIET_DB 且 >= _MIN_PAUSE)的总时长占全片比例。"""
    if len(frames) < 2:
        return 0.0
    dt = _frame_dt(frames)
    total = frames[-1][0] - frames[0][0] + dt
    sil = 0.0
    cur: list[float] | None = None
    for i, (t, db) in enumerate(frames):
        end = frames[i + 1][0] if i + 1 < len(frames) else t + dt
        if db <= _QUIET_DB:
            cur = [t, end] if cur is None else [cur[0], end]
            continue
        if cur is not None and cur[1] - cur[0] >= _MIN_PAUSE:
            sil += cur[1] - cur[0]
        cur = None
    if cur is not None and cur[1] - cur[0] >= _MIN_PAUSE:
        sil += cur[1] - cur[0]
    return sil / total if total > 0 else 0.0


def _bgm_ratio(frames: list[tuple[float, float]]) -> float:
    """BGM 段(连续 >= _BGM_MIN_LEN 高于 _BGM_DB)总时长占全片比例。"""
    if len(frames) < 2:
        return 0.0
    total = frames[-1][0] - frames[0][0] + _frame_dt(frames)
    return sum(b - a for a, b in bgm_spans(frames)) / total if total > 0 else 0.0


def _fill_gaps(
    screens: list[handoff.Screen],
    result: dict[tuple[int, int], tuple[float, float]],
    reserved: frozenset[tuple[int, int]] = frozenset(),
    c: float = 0.0,
) -> tuple[dict[tuple[int, int], tuple[float, float]], int, int]:
    """把未匹配的子项填进已匹配锚点之间的间隙(按原时长比例)。

    返回 (新表, 放弃填充的屏数, 填充项数)。

    DP 丢下的分句(无语音/成本过高)没有新时间,若保留按字数分摊的原时间,会和已
    匹配的邻居重叠(实测:屏内首个子项是没被念的店名,后面的子项对齐到它原来的
    时间之前) → violations 一票否决整次写回,对齐等于没生效。这里按屏把间隙分给
    未匹配子项,保证同屏单调不重叠;间隙不够(每项 < 0.05s)或分配后某项 < 0.05s
    时该屏整屏放弃(不返回它的匹配,保持原时间),不硬造时间,也不让一屏挡住整次写回。
    给了 `c`(秒/mora)时再加一条:分给未匹配子项的间隙短于 _ALIGN_DUR_RATIO x
    c x mora(文本)也整屏放弃——长句不能塞进一小段语气停顿(实测 4.8s 的句子被塞进
    0.48s 的句中停顿)。

    `reserved`(BGM 内保持原时间的子项)当锚点参与顺序检查、时间不变,不进新表。
    """
    out: dict[tuple[int, int], tuple[float, float]] = {}
    dropped = 0
    filled = 0
    for si, sc in enumerate(screens):
        n = len(sc.segments)
        matched = {k: result[(si, k)] for k in range(n) if (si, k) in result}
        if not matched:
            continue
        anchors = {
            k: (sc.segments[k].start, sc.segments[k].end)
            for k in range(n)
            if (si, k) in reserved
        }
        anchors.update(matched)
        cur = sc.start
        times: list[tuple[float, float]] = []
        ok = True
        idx = 0
        while idx < n and ok:
            if idx in anchors:
                a, b = anchors[idx]
                if a < cur - 1e-9 or b - a < 0.05:
                    ok = False
                    break
                times.append((a, b))
                cur = b
                idx += 1
                continue
            j = idx
            while j < n and j not in anchors:
                j += 1
            gap_end = anchors[j][0] if j < n else sc.end
            gap, cnt = gap_end - cur, j - idx
            if gap < 0.05 * cnt:
                ok = False
                break
            w = [
                max(0.0, sc.segments[g].end - sc.segments[g].start)
                for g in range(idx, j)
            ]
            tot = sum(w)
            for gi, g in enumerate(range(idx, j)):
                dur = gap * (w[gi] / tot) if tot > 0 else gap / cnt
                if dur < 0.05:
                    ok = False
                    break
                exp = c * mora(sc.segments[g].text)
                if exp > 0 and dur < _ALIGN_DUR_RATIO * exp:
                    ok = False
                    break
                end = gap_end if g == j - 1 else cur + dur
                times.append((cur, end))
                cur = end
            idx = j
        if not ok or len(times) != n:
            dropped += 1
            continue
        for k, t in enumerate(times):
            if (si, k) in reserved:
                continue
            out[(si, k)] = t
            if k not in matched:
                filled += 1
    return out, dropped, filled


def _pad_spans(
    screens: list[handoff.Screen],
    result: dict[tuple[int, int], tuple[float, float]],
    pad: float = _ALIGN_PAD,
) -> dict[tuple[int, int], tuple[float, float]]:
    """对齐结果前后各留 pad 秒:夹在屏窗内、不越过相邻项的语音边界、同屏不重叠。

    pad <= 0 时直接返回对齐结果(不扩、不夹窗、不做重叠中点)。
    只扩对齐过的子项(没有语音时间的保持原时间)。扩的方向上遇到邻居的语音边界
    就停(后句语音一开口,前句字幕就该收):同屏相邻两项都扩了在重叠处取中点
    (各让一半);只有一方可动时让可动的那方退让,退让后短于 0.05 秒就不退;
    整屏没有对齐结果的不动。
    """
    if pad <= 0:
        return result
    out: dict[tuple[int, int], tuple[float, float]] = {}
    for si, sc in enumerate(screens):
        n = len(sc.segments)
        if not any((si, k) in result for k in range(n)):
            continue
        voice = [result.get((si, k)) for k in range(n)]
        spans: list[list[float]] = []
        movable: list[bool] = []
        for k, s in enumerate(sc.segments):
            if voice[k] is not None:
                a, b = voice[k][0] - pad, voice[k][1] + pad
                if k and voice[k - 1] is not None:
                    a = max(a, voice[k - 1][1])  # 不早于前项语音结束
                if k + 1 < n and voice[k + 1] is not None:
                    b = min(b, voice[k + 1][0])  # 不晚于后项语音开始
                a, b = min(a, voice[k][0]), max(b, voice[k][1])
                spans.append([max(sc.start, a), min(sc.end, b)])
                movable.append(True)
            else:
                spans.append([s.start, s.end])
                movable.append(False)
        for k in range(1, n):
            prev, cur = spans[k - 1], spans[k]
            if cur[0] >= prev[1] - 1e-9:
                continue
            if movable[k - 1] and movable[k]:
                mid = (prev[1] + cur[0]) / 2
                prev[1], cur[0] = mid, mid
            elif movable[k - 1] and cur[0] - prev[0] >= 0.05:
                prev[1] = cur[0]
            elif movable[k] and prev[1] <= cur[1] - 0.05:
                cur[0] = prev[1]
        for k, s in enumerate(sc.segments):
            a, b = spans[k]
            if movable[k] or abs(a - s.start) > 1e-9 or abs(b - s.end) > 1e-9:
                out[(si, k)] = (a, b)
    return out


def align_screens(
    screens: list[handoff.Screen], frames: list[tuple[float, float]]
) -> tuple[dict[tuple[int, int], tuple[float, float]], dict]:
    """按屏窗把子项时间对齐到语音。返回 (新时间表, 统计)。

    新时间表键是 (屏序, 子项序),值是未取整的 (start, end);未命中的子项
    (无语音窗、BGM 内、分句全没排上)不在表里,保持原时间。c 由全部 1:1
    对的中位比迭代自估(_ALIGN_ROUNDS 轮),不改文本、不改屏窗。
    """
    q, use_bgm = _quiet_threshold(frames)
    # 带底噪素材的语音内部弱音也会低于自适应阈值,停顿判据放宽,否则一句被切碎、
    # 语段总时长缩水、c 自估偏小(实测某条 c=0.056 vs 放宽后 0.12)
    min_pause = _MIN_PAUSE if use_bgm else _MIN_PAUSE_NOISY
    uts = utterances(frames, quiet_db=q, min_pause=min_pause)
    bgm = bgm_spans(frames) if use_bgm else []

    def in_bgm(a: float, b: float) -> bool:
        return any(a < y and b > x for x, y in bgm)

    speech = [u for u in uts if not in_bgm(*u)]
    total_mora = sum(mora(s.text) for sc in screens for s in sc.segments)
    result: dict[tuple[int, int], tuple[float, float]] = {}
    kept_bgm: list[tuple[int, int]] = []
    c = 0.0
    if speech and total_mora > 0:
        c = sum(b - a for a, b in speech) / total_mora
        for _ in range(_ALIGN_ROUNDS):
            ratios: list[float] = []
            result = {}
            kept_bgm = []
            for si, sc in enumerate(screens):
                win = []
                for a, b in speech:
                    if not (sc.start <= (a + b) / 2 < sc.end):
                        continue
                    a2, b2 = max(a, sc.start), min(b, sc.end)
                    if b2 - a2 > 0.02:
                        win.append((a2, b2))
                cw: list[float] = []
                owner: list[int] = []
                unsure: set[int] = set()
                for k, s in enumerate(sc.segments):
                    if not s.text.strip():
                        continue
                    mid = (s.start + s.end) / 2
                    if any(x < mid < y for x, y in bgm):
                        kept_bgm.append((si, k))  # BGM 内子项:沿用已有时间
                        continue
                    for p in clauses(s.text):
                        if _UNCERTAIN_RE.search(p):
                            unsure.add(len(cw))
                        cw.append(mora(p))
                        owner.append(k)
                if not win or not cw:
                    continue
                spans, rr = solve(cw, win, c, unsure)
                ratios += rr
                agg: dict[int, list[float]] = {}
                for k, o in enumerate(owner):
                    if spans[k] is None:
                        continue
                    t = agg.setdefault(o, [spans[k][0], spans[k][1]])
                    t[0] = min(t[0], spans[k][0])
                    t[1] = max(t[1], spans[k][1])
                for k, t in agg.items():
                    result[(si, k)] = (t[0], t[1])
            if ratios:
                c = statistics.median(ratios)
    anchors_n = len(result)
    result, dropped, filled = _fill_gaps(screens, result, frozenset(kept_bgm), c)
    result = _pad_spans(screens, result)
    flat = [(si, k) for si, sc in enumerate(screens) for k in range(len(sc.segments))]
    kept = set(kept_bgm)
    same = [key for key in flat if key not in result and key not in kept]
    return result, {
        "screens": len(screens),
        "segments": len(flat),
        "utterances": len(uts),
        "bgm_utterances": len(uts) - len(speech),
        "c": c,
        "aligned": anchors_n,
        "filled": filled,
        "kept_bgm": len(kept_bgm),
        "same": len(same),
        "dropped_screens": dropped,
    }


def _load_rms_cache(path: Path, video: Path) -> list[tuple[float, float]] | None:
    """读 RMS 帧缓存:视频路径+mtime+size 一致才用;坏文件/键变了当未命中。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        st = video.stat()
    except OSError, ValueError:
        return None
    if (
        data.get("video") != str(video.resolve())
        or data.get("mtime") != st.st_mtime_ns
        or data.get("size") != st.st_size
    ):
        return None
    frames = data.get("frames")
    if not isinstance(frames, list):
        return None
    try:
        return [(float(t), float(db)) for t, db in frames]
    except TypeError, ValueError:
        return None


def _save_rms_cache(path: Path, video: Path, frames: list[tuple[float, float]]) -> None:
    """写 RMS 帧缓存(原子写;写不了不影响对齐本身)。"""
    try:
        st = video.stat()
        data = {
            "video": str(video.resolve()),
            "mtime": st.st_mtime_ns,
            "size": st.st_size,
            "frames": [[round(t, 4), round(db, 2)] for t, db in frames],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def align_screens_to_video(
    screens: list[handoff.Screen],
    video: Path | None,
    *,
    quiet: bool = False,
    cache_path: Path | None = None,
) -> dict | None:
    """工作流入口:从视频音轨取 RMS,按屏窗原地对齐子项时间。

    视频缺失/没音轨/取不到音量 → 返回 None(不改时间);ffmpeg 缺失不吞,照常报错。
    `cache_path` 给定时按视频路径+mtime+size 缓存帧表,视频变了自动重取。
    有对齐结果时检查不变量:只拦本次新增的违规(原文件已有的小问题不挡写回);
    通过才写回(毫秒取整),返回统计(stats['violations'] 与是否写回的 applied)。
    """
    if video is None or not Path(video).is_file():
        return None
    v = Path(video)
    frames = _load_rms_cache(cache_path, v) if cache_path else None
    if frames is None:
        try:
            frames = rms_frames(v)
        except SystemExit:
            return None
        if cache_path:
            _save_rms_cache(cache_path, v, frames)
    result, stats = align_screens(screens, frames)
    if not result:
        # 没有可写回的结果时统计仍有意义:告诉调用方"不是没音轨,而是按不猜 BGM /
        # 屏内无语音 / 间隙不够的规则保持原时间",避免静默跳过(只有取不到音轨才 None)。
        stats["violations"] = []
        stats["applied"] = False
        if not quiet:
            if stats["utterances"] and stats["bgm_utterances"] == stats["utterances"]:
                print("语音对齐:音轨全程判为 BGM,保持原时间未写回")
            else:
                print("语音对齐:没有可对齐的子项(屏内无语音/间隙不够),保持原时间未写回")
        return stats
    base = set(violations(screens, {}))
    bad = [v for v in violations(screens, result) if v not in base]
    stats["violations"] = bad
    stats["applied"] = not bad
    if bad:
        if not quiet:
            print(f"语音对齐:不变量违规 {len(bad)} 条,保持原时间未写回")
        return stats
    for (si, k), (a, b) in result.items():
        seg = screens[si].segments[k]
        seg.start, seg.end = round(a, 3), round(b, 3)
    if not quiet:
        print(
            f"语音对齐:{stats['screens']} 屏 {stats['segments']} 子项,"
            f"排上 {stats['aligned']} 子项"
            f"(BGM 内保持 {stats['kept_bgm']},保持原时间 {stats['same']}),"
            f"c={stats['c']:.4f}s/mora"
        )
    return stats
