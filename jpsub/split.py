"""把已有整条译文按句切开对齐成单句段:纯本地,不联网、不调模型。

时间分配复用 pipeline._distribute_dur;译文原子数不足时整条原样保留,
原子数富余时单调对齐——只决定句子归属,绝不按字数比例硬贴文字。
"""

from __future__ import annotations

from . import handoff, pipeline, segment

_SENT_OPEN = "「『"
_SENT_CLOSE = "」』"
# 按比例切译文时优先落点:引号外的这些标点之后
_CUT_PUNCT = "，,、；;。！？!?…‥"


def _quote_atoms(trs: list[str]) -> list[str]:
    """把译文句按引号深度合成原子:切点只落在引号外。

    切成半个引号的字幕观众读不了(「甲。乙。」被切成「甲。」和「乙。」,
    前半句缺闭引号),所以只有引号深度回到 0 才收一个原子。末句仍未闭合
    时把剩余并进最后一个原子——宁可合并,也不切开引号。
    """
    atoms: list[str] = []
    buf: list[str] = []
    depth = 0
    for part in trs:
        for ch in part:
            buf.append(ch)
            if ch in _SENT_OPEN:
                depth += 1
            elif ch in _SENT_CLOSE and depth > 0:
                depth -= 1
        if depth == 0 and buf:
            atoms.append("".join(buf))
            buf = []
    if buf:
        if atoms:
            atoms[-1] += "".join(buf)
        else:
            atoms.append("".join(buf))
    return atoms


def _align(parts: list[str], atoms: list[str]) -> list[list[str]]:
    """把 m 个译文原子按原序切进 n 组(n=原文句数,m>n),一组对应一句原文。

    代价 = Σ|累计译文字符数/译文总字数 - 累计原文字符数/原文总字数|。
    中文译文与日文原文长度不成比例,绝对字数没有可比性;累计比例只用来
    决定第 i 个切点落在哪两个原子之间(归属),不改任何一个字、不重排顺序。

    O(n·m²) 朴素 DP:dp[i][j] = 前 j 个原子分成 i 组的最小代价,
    prev[i][j] 记上一组末端供回溯。切点必落在原子边界,因此天然不切引号。
    """
    n, m = len(parts), len(atoms)
    src_cum = [0.0]
    for part in parts:
        src_cum.append(src_cum[-1] + len(part))
    tr_cum = [0.0]
    for atom in atoms:
        tr_cum.append(tr_cum[-1] + len(atom))
    src_total = src_cum[-1] or 1.0
    tr_total = tr_cum[-1] or 1.0

    inf = float("inf")
    dp = [[inf] * (m + 1) for _ in range(n + 1)]
    prev = [[0] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for i in range(1, n + 1):
        # 前 i 组至少 i 个原子,且要给后面 n-i 组留够原子
        for j in range(i, m - (n - i) + 1):
            cost = abs(tr_cum[j] / tr_total - src_cum[i] / src_total)
            best, best_k = inf, 0
            for k in range(i - 1, j):
                val = dp[i - 1][k] + cost
                if val < best:
                    best, best_k = val, k
            dp[i][j] = best
            prev[i][j] = best_k

    groups: list[list[str]] = [[] for _ in range(n)]
    j = m
    for i in range(n, 0, -1):
        k = prev[i][j]
        groups[i - 1] = atoms[k:j]
        j = k
    return groups


def _ratio_cut(tr: str, parts: list[str]) -> list[str]:
    """译文原子数少于原文句数时,按原文各句字数占比把译文切成 n 段。

    译文把多句并成一句(或漏译一句)时旧逻辑整条保留,一整屏几十上百字就这么
    留成一条字幕;整条保留是绝不允许的。这里按原文句长比例在译文上取对应
    比例位置切开:优先切在引号外的标点后,其次引号外任意字间,最后才切引号内。
    译文字符一字不改、顺序不变,拼接恒等于原译文;每段至少一个字,tr 为空时
    各段都为空串(仍是 n 段,未译状态不丢)。
    """
    n = len(parts)
    if n <= 1:
        return [tr]
    if not tr:
        return [""] * n
    total = sum(len(p) for p in parts) or 1
    depth = 0
    punct: set[int] = set()
    plain: set[int] = set()
    for i, ch in enumerate(tr):
        if ch in _SENT_OPEN:
            depth += 1
        elif ch in _SENT_CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0:
            (punct if ch in _CUT_PUNCT else plain).add(i + 1)
    cuts: list[int] = []
    # 标点后切更自然,但为它多跑几十字不值得:距离打 2 字折扣,让「最近」优先
    cands = sorted(punct | plain)
    cum = 0
    for k in range(1, n):
        cum += len(parts[k - 1])
        target = len(tr) * cum / total
        lo = (cuts[-1] if cuts else 0) + 1
        hi = len(tr) - (n - k)
        if hi < lo:  # 译文比原文句数还短:后面的段只能是空串
            cuts.append(lo)
            continue
        cand = [c for c in cands if lo <= c <= hi]
        if cand:
            cuts.append(
                min(cand, key=lambda c: abs(c - target) - (2.0 if c in punct else 0.0))
            )
        else:
            cuts.append(min(max(round(target), lo), hi))
    out: list[str] = []
    prev = 0
    for c in [*cuts, len(tr)]:
        out.append(tr[prev:c])
        prev = c
    return out


def _align_allow_empty(parts: list[str], atoms: list[str]) -> list[list[str]]:
    """n 句分 m 个译文原子(m<n):允许某些句分不到原子。

    _align 要求每组至少一个原子,原子不足时整条走 _ratio_cut 会让切点与
    译文标点完全错位(实测整屏 11 句只有 9 个原子,比例切把「可恶——!」切到
    上一句、把「就算委托完成了」切成「就算委/托完成了」)。这里改成允许空组:
    DP 让原子边界尽量落在句边界上,分不到原子的句与相邻句共享该原子译文,
    再由 _blocks + _ratio_cut 只在共享块内部按比例切。
    """
    n, m = len(parts), len(atoms)
    src_cum = [0.0]
    for part in parts:
        src_cum.append(src_cum[-1] + len(part))
    tr_cum = [0.0]
    for atom in atoms:
        tr_cum.append(tr_cum[-1] + len(atom))
    src_total = src_cum[-1] or 1.0
    tr_total = tr_cum[-1] or 1.0
    inf = float("inf")
    dp = [[inf] * (m + 1) for _ in range(n + 1)]
    prev = [[0] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for i in range(1, n + 1):
        for j in range(m + 1):
            cost = abs(tr_cum[j] / tr_total - src_cum[i] / src_total)
            best, best_k = inf, 0
            for k in range(j + 1):
                val = dp[i - 1][k]
                if val < best:
                    best, best_k = val, k
            dp[i][j] = best + cost
            prev[i][j] = best_k
    groups: list[list[str]] = [[] for _ in range(n)]
    j = m
    for i in range(n, 0, -1):
        k = prev[i][j]
        groups[i - 1] = atoms[k:j]
        j = k
    return groups


def _blocks(parts: list[str], groups: list[list[str]]) -> list[tuple[list[str], str]]:
    """把分不到原子的句并进相邻非空组的块:块内再按比例切,块边界不动。"""
    out: list[tuple[list[str], str]] = []
    cur_parts: list[str] = []
    cur_tr = ""
    for part, group in zip(parts, groups):
        cur_parts.append(part)
        cur_tr += "".join(group)
        if group:
            out.append((cur_parts, cur_tr))
            cur_parts, cur_tr = [], ""
    if cur_parts:
        if out:  # 尾部空组并进最后一块
            out[-1] = (out[-1][0] + cur_parts, out[-1][1] + cur_tr)
        else:
            out.append((cur_parts, cur_tr))
    return out


def split_translated(segs: list[segment.Segment]) -> tuple[list[segment.Segment], dict]:
    """把「原文多句 + 整条译文」的段拆成单句段。

    单句段原样保留;多句段先按引号合成译文原子:等数一一对应,富余走 _align
    单调对齐(aligned),不足走 _ratio_cut 按原文句长比例切译文(cut)。原子
    不足也绝不整条保留——译文把多句并成一句时整屏长条会漏进字幕。任何分支
    都不改译文字符、不重排顺序。时间用 _distribute_dur 按字数+停顿分配,
    未取整累加、末句强制对齐原段 end。

    返回 (新段列表, stats);stats = segments/expanded/cut/sentences/aligned,
    sentences 是本次拆出的句子总数,aligned 是走 DP 的段数,cut 是按比例切
    译文的段数。幂等:拆过的段原文已是单句,再跑一遍不会变化。
    """
    out: list[segment.Segment] = []
    expanded = cut = sentences = aligned = 0
    for s in segs:
        parts = handoff.split_sents(s.text) if s.text else []
        parts = handoff.merge_short_sents(parts)
        if len(parts) <= 1:
            out.append(s)
            continue
        atoms = _quote_atoms(handoff.split_tr(s.tr or "", commas=True))
        if len(atoms) == len(parts):
            groups = [[atom] for atom in atoms]
        elif len(atoms) > len(parts):
            groups = _align(parts, atoms)
            aligned += 1
        else:
            # 原子不足:先让原子边界尽量对齐句边界,只在共享块内部按比例切
            texts: list[str] = []
            for block_parts, block_tr in _blocks(
                parts, _align_allow_empty(parts, atoms)
            ):
                texts.extend(_ratio_cut(block_tr, block_parts))
            groups = [[t] for t in texts]
            cut += 1
        durs = pipeline._distribute_dur(parts, s.start, s.end)
        prev = cur = s.start
        for k, (part, group, dur) in enumerate(zip(parts, groups, durs)):
            # 只用未取整的累加值,末句强制对齐 s.end:逐句 round 到毫秒会在
            # 极短段把末尾几句压平成 0 时长,渲染出空字幕条目
            cur = s.end if k == len(parts) - 1 else min(cur + dur, s.end)
            out.append(segment.Segment(prev, cur, part, tr="".join(group)))
            prev = cur
        expanded += 1
        sentences += len(parts)
    stats = {
        "segments": len(segs),
        "expanded": expanded,
        "cut": cut,
        "sentences": sentences,
        "aligned": aligned,
    }
    return out, stats
