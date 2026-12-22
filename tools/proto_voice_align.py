"""PROTOTYPE：按 screens.json 的屏窗口做局部对齐（丢弃脚本）。

窗口 = 每屏自己的 [start, end]（屏是整屏可见区间，权威）。
每屏只在自己窗内找音频：窗内数字静音（-85dB 以下、>=0.10s）隔出的语段，
窗内各子项文本按停顿标点切成分句，用 DP 把分句贴到窗内语段上。
一个窗错只影响本屏，不外溢。比例因子 c 由全部 1:1 对的中位比自估，无绝对语速参数。
BGM 屏（窗内无数字静音 >=8s）保持原时间不动。
"""

from __future__ import annotations

import argparse
import math
import pickle
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jpsub import workdir

FRAME_RE = re.compile(r"frame:\S+\s+pts:\S+\s+pts_time:(\d+(?:\.\d+)?)")
RMS_RE = re.compile(r"lavfi\.astats\.Overall\.RMS_level=(-?\d+(?:\.\d+)?|-inf)")
CLAUSE_RE = re.compile(r"[、，,:：…‥・]+")
UNCERTAIN_RE = re.compile(r"[…‥]|・{2,}|。{2,}")


def rms_frames(video: Path) -> list[tuple[float, float]]:
    import subprocess

    cmd = [
        "ffmpeg",
        "-nostats",
        "-i",
        str(video),
        "-vn",
        "-af",
        "astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level",
        "-f",
        "null",
        "-",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stderr
    frames: list[tuple[float, float]] = []
    pts = None
    for ln in out.splitlines():
        m = FRAME_RE.search(ln)
        if m:
            pts = float(m.group(1))
            continue
        m = RMS_RE.search(ln)
        if m and pts is not None:
            frames.append((pts, -90.0 if m.group(1) == "-inf" else float(m.group(1))))
            pts = None
    if not frames:
        raise SystemExit("错误：没取到音量数据，检查视频是否带音轨")
    return frames


def utterances(frames, quiet_db=-85.0, min_pause=0.10):
    """数字静音 >= min_pause 才算停顿；停顿之间的非静音段是语段。"""
    dt = frames[-1][0] - frames[-2][0] if len(frames) > 1 else 0.02322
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


def bgm_spans(frames, quiet_db=-60.0, min_len=8.0):
    spans: list[list[float]] = []
    cur = None
    for i, (t, db) in enumerate(frames):
        end = frames[i + 1][0] if i + 1 < len(frames) else t + 0.02322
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
    out: list[str] = []
    for p in CLAUSE_RE.split(text):
        if not re.search(r"[ぁ-んァ-ヶ一-龥A-Za-z0-9]", p):
            if out:
                out[-1] += p
            continue
        out.append(p)
    return out or [text]


def solve(cw, ut, c, unsure, cap=1.5):
    """窗内：分句权重 cw ↔ 语段 ut。返回每个分句的 (start,end) 或 None。"""
    n, m = len(cw), len(ut)
    INF = float("inf")
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    bk: list[list[tuple | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0

    def cost(dur, w, idx=None):
        if idx is not None and idx in unsure:
            return 0.3
        return min(cap, abs(math.log(dur / (c * w)))) if dur > 0 and w > 0 else cap

    for i in range(n + 1):
        for j in range(m + 1):
            v = dp[i][j]
            if v == INF:
                continue
            if j < m and v + 1.0 < dp[i][j + 1]:
                dp[i][j + 1] = v + 1.0
                bk[i][j + 1] = ("drop_u", i, j)
            if i < n and v + 1.0 < dp[i + 1][j]:
                dp[i + 1][j] = v + 1.0
                bk[i + 1][j] = ("drop_c", i, j)
            if i < n and j < m:
                d = ut[j][1] - ut[j][0]
                cc = v + cost(d, cw[i], i)
                if cc < dp[i + 1][j + 1]:
                    dp[i + 1][j + 1] = cc
                    bk[i + 1][j + 1] = ("1:1", i, j)
                if j + 1 < m:
                    d2 = ut[j + 1][1] - ut[j][0]
                    cc = v + cost(d2, cw[i], i) + 0.6
                    if cc < dp[i + 1][j + 2]:
                        dp[i + 1][j + 2] = cc
                        bk[i + 1][j + 2] = ("1:2", i, j)
                if i + 1 < n:
                    tag = i if (i in unsure or i + 1 in unsure) else None
                    cc = v + cost(d, cw[i] + cw[i + 1], tag) + 0.6
                    if cc < dp[i + 2][j + 1]:
                        dp[i + 2][j + 1] = cc
                        bk[i + 2][j + 1] = ("2:1", i, j)
    bj = min(range(m + 1), key=lambda j: dp[n][j])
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
    for kind, i2, j2 in ops:
        if kind == "1:1":
            spans[i2] = ut[j2]
        elif kind == "1:2":
            spans[i2] = (ut[j2][0], ut[j2 + 1][1])
        elif kind == "2:1":
            a, b = ut[j2]
            mid = a + (b - a) * cw[i2] / (cw[i2] + cw[i2 + 1])
            spans[i2], spans[i2 + 1] = (a, mid), (mid, b)
    ratios = [
        (spans[k][1] - spans[k][0]) / cw[k]
        for k in range(n)
        if spans[k] and k not in unsure and cw[k] > 0
    ]
    return spans, ratios


def violations(screens, result) -> list[str]:
    """写回前不变量:不越屏窗、时长够、同屏按序不重叠。"""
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


def main() -> int:
    ap = argparse.ArgumentParser(description="PROTOTYPE：screens.json 屏窗口内局部对齐")
    ap.add_argument("--work", required=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    wd = workdir.WorkDir.at(Path(args.work))
    screens = wd.read_screens()
    video = max(
        (p for p in wd.root.iterdir() if p.suffix.lower() == ".mp4"),
        key=lambda p: p.stat().st_size,
    )
    cache = Path("/tmp/jpsub_frames") / (
        video.name + f".{int(video.stat().st_mtime)}.pkl"
    )
    if cache.exists():
        frames = pickle.loads(cache.read_bytes())
    else:
        frames = rms_frames(video)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(pickle.dumps(frames))
    uts = utterances(frames)
    bgm = bgm_spans(frames)

    def in_bgm(a: float, b: float) -> bool:
        return any(a < y and b > x for x, y in bgm)

    speech = [u for u in uts if not in_bgm(*u)]
    seg_count = sum(len(sc.segments) for sc in screens)
    c = sum(b - a for a, b in speech) / sum(
        mora(s.text) for sc in screens for s in sc.segments
    )
    result: dict[tuple[int, int], tuple[float, float]] = {}
    kept_bgm: list[tuple[int, int]] = []
    for _ in range(4):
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
                mid = (s.start + s.end) / 2
                if any(x < mid < y for x, y in bgm):
                    kept_bgm.append((si, k))  # BGM 内子项:沿用已有的按字数分配
                    continue
                for p in clauses(s.text):
                    if UNCERTAIN_RE.search(p):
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

    flat = [(si, k) for si, sc in enumerate(screens) for k in range(len(sc.segments))]
    same = [flat_idx for flat_idx, key in enumerate(flat) if key not in result]
    base = set(violations(screens, {}))  # 原文件已有的小问题不挡本次写回
    bad = [v for v in violations(screens, result) if v not in base]
    for v in sorted(base):
        print("原文件已有：", v)
    print(
        f"屏 {len(screens)}，子项 {seg_count}，语段 {len(uts)}（BGM 内 {len(uts) - len(speech)}），"
        f"c={c:.4f}s/mora；窗内排上 {len(result)} 子项，"
        f"BGM 内按字数保持 {len(kept_bgm)} 子项，保持原时间 {len(same)} 子项"
    )
    print("保持原时间子项：", same[:40])
    for key in list(result)[:14]:
        si, k = key
        s = screens[si].segments[k]
        a, b = result[key]
        print(
            f"屏{si:2d}#{k:2d} {s.start:7.3f}-{s.end:7.3f} -> {a:7.3f}-{b:7.3f}  {s.text[:22]}"
        )
    for line in bad[:20]:
        print("违规：", line)
    if not args.apply:
        print("（dry-run，未写回）")
        return 0
    if bad:
        print(f"不变量违规 {len(bad)} 条，未写回")
        return 1
    for (si, k), (a, b) in result.items():
        seg = screens[si].segments[k]
        seg.start, seg.end = round(a, 3), round(b, 3)
    wd.backup(wd.screens)
    wd.write_screens(screens)
    print(f"已写回：{wd.screens}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
