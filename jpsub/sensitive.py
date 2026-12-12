"""画面敏感文字自动打码:独立词表 + 复用已有 OCR 原文 + 定位到像素框。

流程(打码总在 OCR 之后,不额外做全量逐帧 OCR):
1. 读 <工作目录>/.jpsub/segments.json 的画面原文(text),按词表做子串匹配,得到命中段;
2. 对每个命中段取代表帧(段中点)定位敏感词像素框:
   - 含位置版 OCR(accurate/general):按行框与行内字符序号比例切出整词框;
   - 降级(含位置版额度/可用性用尽,或 --sensitive-locate algo):算法在帧内检测文字行,
     把该段原文按行宽容量对应到检测到的行,再按字符序号比例切框;
3. 命中段的打码区间 = 段(长句模式为该屏)的 start/end 各外扩 pad 秒(--sensitive-pad,
   默认 1.0;实际不少于一个 OCR 抽帧间隔),宁可多盖一秒,不能漏帧露出文字;
   相邻段中位置重合且同一批词的框合并为一条;
4. 结果写 <工作目录>/.jpsub/masks.sensitive.json,由既有 `jpsub maskapply` 应用。

手工 masks.json 与其它文件不受影响。
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from . import handoff, settings, workdir
from .frames import video_duration, video_size
from .mask import frame_jpeg
from .masks import MaskEntry, save_masks

EFFECT = "color:000000"  # 遮挡效果口径与手工基线一致
VOL = 1.0
MERGE_GAP = 1.0  # 相邻段同位置同词的框间隔不超过该秒数时合并
LINE_ROW_FRAC = 0.02  # 一行至少占整帧宽度该比例的文字像素才算文字行
LINE_MIN_H = 8  # 文字行最小高度(px)
LINE_MAX_FRAC = 0.09  # 文字行最大高度(占帧高):更高的多为画面/图案,不是字幕行
FPS = 1.0  # 兜底逐帧 OCR 的抽帧率(仅 segments.json 缺失时使用)
WORD_PAD = 3  # 词框每侧外扩像素:字距紧邻的假名不糊边,又不会吞掉邻字
PURE_LINE_RATIO = 0.2  # 命中字占该行可见字宽超过该比例即视为「整行即词」
FONT_RATIO = 0.9  # 日文方块字宽约为行高的倍数(算法定位估行容量用)


def masks_path(work: Path) -> Path:
    """自动敏感打码结果文件路径(与手工 masks.json 区分)。"""
    return workdir.WorkDir.at(work).hidden / "masks.sensitive.json"


def words_file(work: Path) -> Path:
    """工作目录下的词表文件 sensitive.txt。"""
    return work / "sensitive.txt"


def program_words_file() -> Path:
    """程序目录的敏感词表文件(仓库根;打包后为 exe 所在目录),随仓库分发。"""
    return settings.program_root() / "sensitive.txt"


NO_WORDS_MSG = (
    "错误:找不到敏感词表。请在工作目录或程序目录放 sensitive.txt(每行一词,# 注释),"
    "或用 --sensitive-words 指定。"
)


def load_words(work: Path, path: Path | None = None) -> list[str]:
    """读敏感词表:--sensitive-words > 工作目录 sensitive.txt > 程序目录 sensitive.txt。

    文件每行一词,`#` 起始为注释,空行忽略。代码里没有内置词表:都找不到时报错,
    避免「删掉某个词反而被内置表命中」。"""
    if path:
        cands = [Path(path)]
        explicit = True
    else:
        cands = [words_file(work), program_words_file()]
        explicit = False
    for cand in cands:
        if not cand.is_file():
            continue
        words = [
            line.strip()
            for line in cand.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if words:
            return words
    if explicit:
        raise SystemExit(f"错误:敏感词表为空或不存在:{path}")
    raise SystemExit(NO_WORDS_MSG)


def find_words(text: str, words: list[str]) -> list[tuple[int, str]]:
    """返回 text 中命中的 [(起始字符序号, 词)],按位置排序。

    精确子串匹配;同一位置只保留最长的词,被更长命中覆盖的不再单列。"""
    if not text:
        return []
    best: dict[int, str] = {}
    for w in words:
        i = text.find(w)
        while i >= 0:
            cur = best.get(i)
            if cur is None or len(w) > len(cur):
                best[i] = w
            i = text.find(w, i + 1)
    spans = sorted(best.items(), key=lambda kv: (kv[0], -len(kv[1])))
    kept: list[tuple[int, str]] = []
    for start, word in spans:
        if any(s <= start < s + len(w) for s, w in kept):
            continue  # 已被更早开始的命中覆盖
        kept.append((start, word))
    return kept


def _char_width(ch: str) -> float:
    """字符估算宽度:全角 1.0,半角(半角片假名/拉丁/半角括号)0.5。

    日文字幕行混着 `「`、`…`、`。`、半角括号与拉丁字母,一律按等宽切框会让命中词
    整体漂移(实测 640x360 素材偏 2~8px),所以按东亚宽度累加。"""
    import unicodedata

    return 1.0 if unicodedata.east_asian_width(ch) in ("W", "F", "A") else 0.5


def _profile(mask, *, vertical: bool) -> list[int]:
    """掩膜沿某一轴的墨迹像素计数:vertical=True 每列一数(横向投影),否则每行一数。

    掩膜是 PIL 'L' 图(0/255),按行切片后 `bytes.count(255)` 计数——切片与计数都在 C
    层完成,不需要 numpy(`jpsub[auto]` 才是 numpy 的唯一来源)。"""
    from PIL import Image

    m = mask.transpose(Image.Transpose.TRANSPOSE) if vertical else mask
    w, h = m.size
    data = m.tobytes()
    return [data[i * w : (i + 1) * w].count(255) for i in range(h)]


def _ink_span(
    mask, box: tuple[int, int, int, int]
) -> tuple[float, float, int, int] | None:
    """行框内文字的 (有效宽度, 起点偏移, 起点前被排除的窄块数, 终点后被排除的窄块数)。

    文字掩膜是模糊差取正,背景纹理/描边会在个别列留 1~2 个像素,直接用首末非零列
    会把范围扩至行框边缘;故按列分组(连续 ≥2 列有墨迹才成型),再丢弃宽度不足
    「行高 1/3」的块定正文范围——行首符号 `・`(实测 5px)与行框外残留噪点都在这个
    量级,而正文字形(含连笔后独立成块的字、窄字 `、`/`ー`)都在 8px 以上。"""
    x, y, w, h = box
    sub = mask.crop((x, y, x + max(1, w), y + max(1, h)))  # 越界部分由 PIL 填 0
    if sub.getbbox() is None:
        return None
    col = _profile(sub, vertical=True)
    blocks: list[tuple[int, int]] = []
    i0 = None
    for i, v in enumerate(col):
        if v >= 2:
            i0 = i if i0 is None else i0
        elif i0 is not None:
            blocks.append((i0, i))
            i0 = None
    if i0 is not None:
        blocks.append((i0, len(col)))
    if not blocks:
        return None
    # 起点:第一个宽度达到「行高 1/3」的块——行首符号 `・`(实测 5px)与零散噪点
    # 都比正文字块窄得多,不能算正文起点;终点:其后最远的、同样够宽的块的末端
    thin = max(3, round(h / 3))
    solid = [b for b in blocks if b[1] - b[0] >= thin]
    if not solid:
        solid = blocks
    left = solid[0][0]
    right = max(b[1] for b in solid)
    # 行首符号 `・` 与行末标点 `。`/`」` 被排除出正文范围,但它们各占一个全角字位:
    # 不告诉调用方,`墨迹宽 ÷ 字宽单位数` 会把这些字位算进分母却不算进墨迹(实测行末
    # 一个 `。` 让字宽从 20.0 掉到 17.8,行末词左偏近 1 个字),起点一侧同理(起点已
    # 跳过这些块,字符序号也要跟着扣)。两侧分开返回,调用方各用各的。
    head = sum(1 for b in blocks if b[1] <= left)
    tail = sum(1 for b in blocks if b[0] >= right)
    return float(right - left), float(left), head, tail


def _split_box(
    box: tuple[int, int, int, int],
    text: str,
    start: int,
    length: int,
    mask=None,
):
    """在行框内切出 text[start:start+length] 的像素框。

    字宽按字符东亚宽度累加(全角 1、半角 0.5)乘「行内实测字宽」,起点取行内墨迹起点:
    行框自带左右留白与首行缩进,直接按行框宽比例切会整体偏移(实测 640x360 素材偏 2~8px)。
    居中对话框行两侧留白可达 10px 以上,只看行高会整体偏左(实测 `股間` 偏 30px);
    没有文字掩膜可用时才退回 0.9×行高估算字宽。"""
    x, y, w, h = box
    if not text:
        return (x, y, max(3, w), max(3, h))
    # 非空白字符序号:找词用的是原文(含空格),比例分母只用可见字符
    ink_idx: dict[int, int] = {}
    for i, ch in enumerate(text):
        if not ch.isspace():
            ink_idx[i] = len(ink_idx)
    i0 = ink_idx.get(start)
    i1 = ink_idx.get(start + length - 1)
    if i0 is None or i1 is None:
        return (x, y, max(3, w), max(3, h))
    ink = "".join(ch for ch in text if not ch.isspace())
    prefix = [0.0]
    for ch in ink:
        prefix.append(prefix[-1] + _char_width(ch))
    total = prefix[-1] or 1.0
    got = _ink_span(mask, box) if mask is not None else None
    head_units = got[2] if got else 0  # 起点已跳过的窄块(行首 `・` 之类)
    left = float(x + got[1]) if got else float(x)
    # 字宽两种估计:行内墨迹宽 ÷ 字宽单位数(该行真实字宽)与 0.9×行高(兜底)。
    # 取行高估算会让字宽偏大 5~10%,按字符序号累加的偏移随之放大(640x360 素材实测
    # 行高 24、真实字宽 19.7,第 11 个字右偏 1 个字 ≈21px),故有墨迹时用它,
    # 只有墨迹明显偏窄(掩膜漏掉行首/行尾字,宽不足行高一半)才退回行高估算。
    unit = FONT_RATIO * h
    if got and got[0] > 0:
        # 墨迹跨度对应的可见字宽单位数就是 total(全角 1、半角 0.5),
        # 这样半角括号/拉丁字母不会被当成一个全角字位;被排除到正文范围之外的
        # 行首符号/行末标点要扣出分母(它们的墨迹只有几个像素,却各占一个全角字位)
        denom = total - got[2] - got[3]
        measured = got[0] / denom if denom > 0 else 0.0
        if measured >= 0.5 * FONT_RATIO * h:
            unit = measured
    a = left + max(0.0, prefix[i0] - head_units) * unit
    b = left + max(0.0, prefix[i1 + 1] - head_units) * unit
    return (
        round(a) - WORD_PAD,
        y,
        max(3, round(b - a) + 2 * WORD_PAD),
        max(3, h),
    )


def _word_boxes(
    pairs: list[tuple[str, tuple[int, int, int, int]]], words: list[str], mask=None
):
    """[(行文本, 行框)] → 命中词的整词框列表(有文字掩膜时用它精确取行内墨迹范围)。"""
    out: list[tuple[int, int, int, int]] = []
    for text, box in pairs:
        for start, word in find_words(text, words):
            out.append(_split_box(box, text, start, len(word), mask))
    return out


def _mask_of(image):
    """帧 → 全分辨率文字掩膜(PIL 'L',0/255);无文字时返回 None。

    掩膜与下面的投影统计都只用 Pillow:本模块不引入 numpy(`jpsub[auto]` 才是 numpy
    的唯一来源),不装它也能精确定位,不会静默退化成「只按行高等分」。"""
    from . import frames as frames_mod

    m = frames_mod._binary_mask(image)
    return m if m.getbbox() else None


def _line_boxes(image) -> list[tuple[int, int, int, int]]:
    """算法检测帧内文字行:复用 frames 的文字掩膜(局部对比+亮度门槛)做水平投影分组,
    返回按 y 排序的 (x,y,w,h)。只留高度像字幕行的带,过高的多为图案/色块。"""
    m = _mask_of(image)
    if m is None:
        return []
    w, h = m.size
    rows = _profile(m, vertical=False)
    thr = max(3, int(w * LINE_ROW_FRAC))
    bands: list[tuple[int, int]] = []
    y = 0
    while y < h:
        if rows[y] < thr:
            y += 1
            continue
        y0 = y
        gap = 0
        while y < h and (rows[y] >= thr or gap < 2):
            gap = 0 if rows[y] >= thr else gap + 1
            y += 1
        y1 = y - gap
        if LINE_MIN_H <= y1 - y0:
            bands.append((y0, y1))
    out: list[tuple[int, int, int, int]] = []
    max_h = max(LINE_MIN_H, round(LINE_MAX_FRAC * h))
    for y0, y1 in bands:
        if y1 - y0 > max_h:
            continue  # 过高的带多为图案/色块,不是字幕行
        cols = _profile(m.crop((0, y0, w, y1)), vertical=True)
        xs = [i for i, c in enumerate(cols) if c > 0]
        if len(xs) < 4:
            continue
        x0, x1 = xs[0], xs[-1] + 1
        if x1 - x0 < LINE_MIN_H:
            continue
        out.append((x0, y0, x1 - x0, y1 - y0))
    return out


def _algo_pairs(boxes: list[tuple[int, int, int, int]], text: str):
    """算法降级:把该段 OCR 原文的每一行,按「能装下这一行」的行框就近对应。

    行框容量按「行宽 ÷ (0.9×行高)」估算(日文方块字宽约为行高的 0.9 倍);每个
    行框只配一行,取容量刚好装得下该行(且不超过 1.6 倍)的最小行框;没有合适的
    行框就跳过该行——宁可漏框,不误盖。"""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()] or [text or ""]
    used: set[int] = set()
    pairs: list[tuple[str, tuple[int, int, int, int]]] = []
    for line in lines:
        n = len("".join(line.split()))
        if not n:
            continue
        best, best_cap = -1, 0
        for i, box in enumerate(boxes):
            if i in used:
                continue
            cap = round(box[2] / (FONT_RATIO * max(1, box[3])))
            if cap < n or cap > 1.6 * n:
                continue  # 装不下或多装太多:不是这一行的行框
            if best < 0 or cap < best_cap:
                best, best_cap = i, cap
        if best < 0:
            continue
        used.add(best)
        pairs.append((line, boxes[best]))
    return pairs


def _in_text(word: str, text: str) -> bool:
    """该词是否确实出现在段原文里(跨帧核对用:画面换了内容时 OCR 会把旧文字按旧坐标报回来)。"""
    return word in (text or "")


def _anchor(
    rows: list[tuple[str, tuple[int, int, int, int]]],
    words: list[str],
    text: str,
) -> list[tuple[str, tuple[int, int, int, int]]]:
    """在含位置版识别结果里找「该段原文确实包含的敏感词」所在的所有整行,逐行返回。

    一屏多行时每一行都可能有命中词(实测 84~123.5s 整屏段第 2 行有「雄膣/穴/精液」、
    第 4 行有「肛門」):早期版本只返回坐标最靠上的一行,下方各行的命中词整行漏框,
    与算法路径 `_vote_lines` 的逐行保留行为也不一致。这里收齐所有满足条件的行,
    由 `_word_boxes` 逐行切框;rows 是同一次识别的返回,不额外消耗额度。

    画面换了内容时 OCR 仍会把旧文字按旧坐标报回来(实测整屏字幕切换后 `股間` 仍报在
    上一屏的位置),故除「画面识别里是否含该词」外,还须核对它是否仍在该段原文里。

    同屏另一条更长的行里含该词(如 `性欲増進剤` 之于段原文 `性欲`)不作排除:实测 304 段
    里 16 个命中词的上下文几乎都夹在正文中(词占整行比例低至 0.05),按「整行就是词条」
    去筛会把真命中全部漏掉;而切框是按字符位置算的,词在长行里同样切得准。"""
    found: list[tuple[str, tuple[int, int, int, int]]] = []
    for line, box in rows:
        for _pos, word in find_words(line, words):
            if not _in_text(word, text):
                continue
            # 画面里的行若是同屏另一条更长的内容,而该词只是其中一段(实测 `性欲増進剤`
            # 之于段原文 `性欲`),按行内比例切框仍落在该词上,不必拒绝;真正要拦的是词已
            # 不在段原文里的旧屏结果,上面的 _in_text 已经覆盖。
            found.append((line, box))
            break  # 一行只收一次,该行所有命中词由 _word_boxes 统一切框
    return found


def _pure_ratio(line: str, word: str) -> float:
    """命中词占该行可见字宽的比例。"""
    ink = sum(_char_width(c) for c in line if not c.isspace())
    return sum(_char_width(c) for c in word) / ink if ink else 0.0


def _short_line_guard(
    text: str,
    words: list[str],
    boxes: list[tuple[int, int, int, int]],
) -> list[tuple[str, tuple[int, int, int, int]]]:
    """算法定位的短行保护:段原文只有一行、且整行就是一个敏感词(如 `・拓也特製媚薬`)时,
    只保留容量与该词长度相称的行框;画面已换为整屏字幕行时容量不符,该帧不出框。

    算法路径没有 OCR 文本可核对,只能凭「行框容量是否与这个词相称」判,所以需配合
    跨帧投票(`_vote_lines`)一起用:单帧看不出的错位由多帧一致性兜住。"""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if len(lines) != 1:
        return []
    line = lines[0]
    hits = find_words(line, words)
    # 行首符号(`・`/`●`)不是字,不计入「整行就是这个词」的判定
    ink_n = len("".join(line.split()).lstrip("・●○◆◇■□▶►★☆※*"))
    if not hits or sum(len(w) for _s, w in hits) < ink_n:
        return []
    kept = []
    for box in boxes:
        # 行框容量(按行高折算的字数)须与该词长度相称:画面换为整屏字幕行时容量为
        # 该词长度数倍,按词长切分将超出该词范围,故丢弃该框
        cap = box[2] / (FONT_RATIO * max(1, box[3]))
        if abs(cap - ink_n) > 0.5 * ink_n:
            continue
        kept.append(box)
    return [(line, box) for box in kept]


def _vote_lines(
    per_frame: list[list[tuple[str, tuple[int, int, int, int]]]], words: list[str]
):
    """跨采样帧投票(按行):同一「命中行 + 同一行框」在至少半数帧里成立才算数。

    段内画面切换时不同帧会给出互相矛盾的行(旧画面报旧文字、新画面报新内容),
    直接取并集会包含无关行;投票后取并集成最小外接矩形。"""
    if not per_frame:
        return []
    need = max(1, (len(per_frame) + 1) // 2)
    groups: list[tuple[str, list[tuple[int, int, int, int]]]] = []
    for frame_pairs in per_frame:
        seen: set[tuple[str, tuple[int, int, int, int]]] = set()
        for line, box in frame_pairs:
            key = (line, box)
            if key in seen:  # 同一帧内重复不计票
                continue
            seen.add(key)
            for g in groups:
                if g[0] == line and all(
                    abs(g[1][0][i] - box[i]) <= 2 * WORD_PAD for i in (0, 1)
                ):
                    g[1].append(box)
                    break
            else:
                groups.append((line, [box]))
    out: list[tuple[str, tuple[int, int, int, int]]] = []
    for line, boxes in groups:
        if len(boxes) < need or not find_words(line, words):
            continue
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[0] + b[2] for b in boxes)
        y1 = max(b[1] + b[3] for b in boxes)
        out.append((line, (x0, y0, max(3, x1 - x0), max(3, y1 - y0))))
    return out


def _iou(a: MaskEntry, b: MaskEntry) -> float:
    x0, y0 = max(a.x, b.x), max(a.y, b.y)
    x1 = min(a.x + a.w, b.x + b.w)
    y1 = min(a.y + a.h, b.y + b.h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union else 0.0


def _merge(entries: list[MaskEntry]) -> list[MaskEntry]:
    """相邻段中位置重合(交并比 >= 0.5)且时间间隔不超过 MERGE_GAP 的框合并为一条。"""
    out: list[MaskEntry] = []
    for m in sorted(entries, key=lambda e: e.start):
        for i, o in enumerate(out):
            gap = max(m.start - o.end, o.start - m.end)
            if gap <= MERGE_GAP and _iou(o, m) >= 0.5:
                out[i] = MaskEntry(
                    min(o.start, m.start),
                    max(o.end, m.end),
                    o.x,
                    o.y,
                    o.w,
                    o.h,
                    o.effect,
                    o.vol,
                )
                break
        else:
            out.append(m)
    return sorted(out, key=lambda e: e.start)


def _segments_from_frames(video: Path, work: Path, engine, quiet: bool) -> list:
    """segments.json 缺失时的兜底:抽全屏帧逐帧 OCR 取画面原文(消耗 OCR 额度)。"""
    from . import frames as frames_mod
    from .segment import Segment

    if not quiet:
        print("[sensitive] 未找到 segments.json,回退到逐帧 OCR 取文本(消耗 OCR 额度)")
    tmp = workdir.WorkDir.at(work).hidden / "sensitive_frames"
    try:
        paths = frames_mod.extract_frames(video, tmp, fps=FPS, crop="1", quiet=quiet)
        texts = engine.run_many(paths, lines=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return [
        Segment(i / FPS, (i + 1) / FPS, (t or "").strip(), "")
        for i, t in enumerate(texts)
    ]


def _screen_spans(
    work: Path, seg_file: Path, segs: list
) -> list[tuple[float, float]] | None:
    """长句模式下每屏的可见区间(拆句前的 OCR 原始段),非长句模式返回 None。

    长文模式会按句长比例把一屏文字拆成多段(`pipeline.expand_long_segments`),拆出来的
    段边界是「这句分摊到的秒数」,不是画面上这屏的可见时间:同一屏各句首尾相接,敏感词
    命中其中一句就只盖那几秒,而该行文字在整屏期间一直可见(实测 15.0~53.5s 的一屏被拆成
    15~32 / 32~37.7 / 37.7~47.1 / 47.1~53.5 四段,命中词只盖到 32.0 就断)。原始段的
    start/end 才是这屏的可见区间,故长句模式用它算打码时间。

    没有原始备份、或原始段不比拆句段粗(用户改过/还原过)时返回 None,按段边界照旧处理。"""
    if not handoff.read_meta(seg_file).get("long"):
        return None
    orig = workdir.WorkDir.at(work).segments_orig
    if not orig.is_file():
        return None
    try:
        hosts = handoff.read_segments(orig)
    except OSError, ValueError, KeyError, TypeError:  # 备份损坏:退回段边界,不影响打码
        return None
    if len(hosts) >= len(segs):
        return None
    # 段数满足不代表是同一批结果(备份可能来自上一次 OCR):要求拆句段的原文确实能在
    # 某一屏的原文里找到(去空白后子串)。容忍少量手改(编辑页改过的句子不再是子串),
    # 超过两成就整段不信这份备份,退回段边界。
    screen_text = ["".join((h.text or "").split()) for h in hosts]
    miss = 0
    for seg in segs:
        text = "".join((seg.text or "").split())
        if text and not any(text in st for st in screen_text):
            miss += 1
    if miss > max(1, len(segs) // 5):
        return None
    return [(s.start, s.end) for s in hosts]


def _screen_index(
    spans: list[tuple[float, float]], start: float, end: float
) -> int | None:
    """与 [start,end) 重叠最长的那一屏;完全无重叠返回 None(时间轴对不上就不用它)。"""
    best, best_ov = None, 0.0
    for i, (s, e) in enumerate(spans):
        ov = min(end, e) - max(start, s)
        if ov > best_ov:
            best, best_ov = i, ov
    return best


def _ocr_frame_dur(work: Path) -> float:
    """OCR 抽帧间隔(秒):段边界最多比真实画面晚/早一帧。

    读工作目录 OCR 缓存的抽帧几何(`.jpsub/ocr-cache.json` 的 `__meta__.geom.fps`,
    改过 --fps 时缓存会整批作废并重写),读不到就用 settings.FPS。"""
    path = workdir.WorkDir.at(work).ocr_cache
    try:
        meta = json.loads(path.read_text(encoding="utf-8")).get("__meta__") or {}
        geom = meta.get("geom") or {}
        fps = float(geom.get("fps") or 0) if isinstance(geom, dict) else 0.0
    except OSError, ValueError, TypeError, AttributeError:
        fps = 0.0
    if fps <= 0:
        try:
            fps = float(settings.FPS)
        except TypeError, ValueError:
            fps = 0.0
    return 1.0 / fps if fps > 0 else 0.5


def _margin(work: Path, pad: float | None) -> float:
    """时间余量:--sensitive-pad 优先,其次 .env 的 SENSITIVE_PAD;且不少于一个抽帧间隔。

    .env 是手写文件,值写成字符串(`SENSITIVE_PAD = "1.5"`)或写错时不该让整条打码链
    崩掉,取不到数就按 0 处理——下面的抽帧间隔会兜住。"""
    try:
        base = float(settings.SENSITIVE_PAD if pad is None else pad)
    except TypeError, ValueError:
        base = 0.0
    return max(base, _ocr_frame_dur(work))


def _hit_window(
    seg,
    spans: list[tuple[float, float]] | None,
    duration: float,
    margin: float,
) -> tuple[float, float]:
    """命中段的打码区间:基准区间两端各外扩 margin 秒,再夹到片长内。

    基准区间默认是命中的字幕段;长句模式下换成它所属的整屏区间(`_screen_spans`),
    否则同屏里只盖到该句分摊到的那几秒。

    外扩不再夹到相邻段/相邻屏的边界:段边界来自 OCR 抽帧,比真实画面最多晚/早一帧,
    夹到边界就等于「正好从文字出现那一帧开始」,漏一帧就露出没打码的字。margin 由
    `_margin` 保证不少于一个抽帧间隔,宁可多盖一秒也不漏(相邻内容多盖一点无妨)。"""
    start, end = seg.start, seg.end
    if spans:
        hi = _screen_index(spans, seg.start, seg.end)
        if hi is not None:
            start, end = spans[hi]
    return max(0.0, start - margin), min(duration, end + margin)


def _sample_times(seg) -> list[float]:
    """段内采样时刻:优先段末(静止段的关键帧在该处,OCR 原文与画面最一致),
    再取段中点与段首。逐个采样、一旦定位到词即停,命中时只消耗一次含位置版请求。"""
    out: list[float] = []
    for t in (seg.end - 0.2, (seg.start + seg.end) / 2, seg.start + 0.2):
        t = max(0.0, t)
        if not any(abs(t - o) < 0.2 for o in out):
            out.append(t)
    return out


def detect(
    video: Path,
    work: Path | None = None,
    *,
    words_file_path: Path | None = None,
    pad: float | None = None,
    locate: str = "auto",
    quiet: bool = False,
) -> Path:
    """自动检测画面敏感汉字并写出掩膜文件,返回结果路径。

    locate: auto=含位置版优先、额度/可用性用尽降级算法;ocr=只用含位置版;
    algo=只用算法定位(不调用含位置版接口)。
    """
    from . import ocr

    video = Path(video)
    if not video.is_file():
        raise SystemExit(f"错误:视频不存在:{video}")
    work = work or workdir.WorkDir.of(video).root
    # 词表先校验:缺词表是配置错误,不能等到烧完一整轮 OCR 才发现
    words = load_words(work, words_file_path)
    engine = None
    seg_file = workdir.WorkDir.at(work).segments
    if seg_file.is_file():
        segments = handoff.read_segments(seg_file)  # 复用已有原文,不再消耗 OCR 额度
    else:
        engine = ocr.make_engine()
        segments = _segments_from_frames(video, work, engine, quiet)
    hits = [
        (i, s, find_words(s.text or "", words))
        for i, s in enumerate(segments)
        if s.text and find_words(s.text or "", words)
    ]
    if not hits:
        raise SystemExit(f"错误:没有段命中敏感词表({len(words)} 个词),未生成掩膜。")
    # 长句模式下段边界是「这句分摊到的秒数」,打码时间按它所属的整屏区间算
    spans = _screen_spans(work, seg_file, segments) if seg_file.is_file() else None

    if locate == "algo":
        use_pos = False
    else:
        engine = engine or ocr.make_engine()
        use_pos = isinstance(engine, ocr.BaiduOcrEngine)
    if locate == "ocr" and not use_pos:
        raise SystemExit(
            "错误:--sensitive-locate ocr 需要百度 OCR 引擎(含位置版接口)。"
        )

    vw, vh = video_size(video)
    duration = video_duration(video)
    # 余量至少一个抽帧间隔:段边界比真实画面最多差一帧,漏一帧就露字
    margin = _margin(work, pad)
    entries: list[MaskEntry] = []
    if not quiet:
        print(f"敏感词表 {len(words)} 个词,命中 {len(hits)}/{len(segments)} 段")
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="jpsub_sensitive_") as tmpdir:
        frame = Path(tmpdir) / "frame.jpg"
        ranked: dict[float, list] = {}  # 采样时刻 -> 含位置版行结果(同刻只识别一次)
        for n, (_idx, seg, _seg_hits) in enumerate(hits, 1):
            times = _sample_times(seg)
            stamps: list[tuple[str, tuple[int, int, int, int]]] = []  # 命中行(含行框)
            stamp_t = times[0]  # 命中行所在帧:切框用它取墨迹,混用别的帧会整体偏移

            def sample(t: float) -> list | None:
                """取某时刻的含位置版行结果(同刻只识别一次);None 表示该接口不可用。"""
                if t not in ranked:
                    frame.write_bytes(frame_jpeg(video, t))
                    ranked[t] = engine.run_lines_pos(frame)
                return ranked[t]

            if use_pos:
                for t in times:
                    rows = sample(t)
                    if rows is None:
                        if locate == "ocr":
                            raise SystemExit(
                                "错误:含位置版接口不可用(额度用尽),"
                                "无法满足 --sensitive-locate ocr。"
                            )
                        use_pos = False
                        if not quiet:
                            print("[sensitive] 含位置版不可用,降级为算法定位")
                        break
                    # 画面换内容后 OCR 仍会按旧坐标报旧文字:核对命中词是否还在段原文里
                    found = _anchor(rows, words, seg.text or "")
                    if found:
                        stamps, stamp_t = found, t
                        break  # 已定位到词,不再多花额度;同屏多行命中全部保留
            # 时间区间:段(长句模式为该屏)两端各外扩 margin 秒(会越过相邻边界)
            start_t, end_t = _hit_window(seg, spans, duration, margin)
            # 位置版没给出与原文一致的命中时(画面已换内容/一个字都没认到),改用算法逐帧定位
            if not stamps:
                per_frame: list[list[tuple[str, tuple[int, int, int, int]]]] = []
                for t in times:  # 算法定位不占额度,多采几帧提高覆盖
                    frame.write_bytes(frame_jpeg(video, t))
                    with Image.open(frame) as im:
                        lb = _line_boxes(im)
                    guard = _short_line_guard(seg.text or "", words, lb)
                    pairs = guard or _algo_pairs(lb, seg.text or "")
                    per_frame.append(
                        [(ln, bx) for ln, bx in pairs if find_words(ln, words)]
                    )
                stamps.extend(_vote_lines(per_frame, words))  # 多行各自含词时逐行保留
            boxes: list[tuple[int, int, int, int]] = []
            if stamps:
                frame.write_bytes(frame_jpeg(video, stamp_t))
                with Image.open(frame) as im:
                    boxes = _word_boxes(stamps, words, _mask_of(im))
            if boxes and end_t <= start_t and not quiet:
                print(
                    f"[sensitive] 段 {seg.start:.1f}~{seg.end:.1f} 区间退化(超出片长?),跳过"
                )
            for x, y, w, h in boxes if end_t > start_t else ():
                x = max(0, min(x, vw - 3))
                y = max(0, min(y, vh - 3))
                w = max(3, min(w, vw - x))
                h = max(3, min(h, vh - y))
                entries.append(MaskEntry(start_t, end_t, x, y, w, h, EFFECT, VOL))
            if not quiet:
                print(
                    f"[sensitive] {n}/{len(hits)} 段 {seg.start:g}~{seg.end:g}s 框 {len(boxes)}"
                )

    merged = _merge(entries)
    if not merged:
        raise SystemExit("错误:未能定位到任何敏感词框,未生成掩膜。")
    out = masks_path(work)
    save_masks(merged, out)
    print(
        f"完成:敏感汉字打码 {len(merged)} 条 -> {out}"
        + (f"(本次 OCR 请求 {ocr.REQUESTS} 次)" if ocr.REQUESTS else "")
    )
    print(f"应用:{'jpsub maskapply'} {video} {out}")
    return out
