"""segments.json 中心数据层:段落读写、原始备份。程序不发任何网络请求。

原文与译文统一存在 segments.json (Segment.text / Segment.tr);OCR 完成后
另存一份原始备份 segments.orig.json,供译文调整器一键还原改动。
"""

from __future__ import annotations

import json
from pathlib import Path

from . import utils
from .cache import TranslationCache
from .segment import Segment

# 未译占位标记:AI 未返回译文(内容审查拦截、单批失败等)时,tr 记为该值,
# 不进缓存、不参与渲染,可在译文调整器里一眼看出并重翻。
UNTRANSLATED_MARK = "[[未译]]"

# 长文拆句:引号感知扫描,替代旧正则。规则:
# - 句末符号(。 与半角 !?)只在引号外拆,且后随句末符号/闭引号时不拆
# - 闭引号(」』)后,只有后续不是续接助词(「という印象」这类引号作句中成分)时才拆;
#   紧跟的句末符号不断开(「そうだ」。——右引号是句末标点的前半,断开会留下单独
#   一个"。" 被当成一句送翻,译文标点错位)
# - 连续"!!!!"、引号内的"!"等不再产生碎句(旧正则会把「来たそ!!!!」拆出 4 个"!"废句)
# - 引号内的句末符号到最近闭引号还隔着 >= _QUOTE_MISS_GAP 字,视为 OCR 漏闭引号
#   (「…?」と 被认成「…?と」后闭引号落到很远),就地拆;正常短引号句仍整句不拆
# - 只由句末标点构成的碎句(。!?!)不单独成句,原位并入前一句
SENT_END = "。!?"  # 句末符号集合(含半角 ! 与 ?;"。"与全角"!"同属句末)
_SENT_END = SENT_END  # 内部别名,外部请用 SENT_END
_SENT_OPEN = "「『"
_SENT_CLOSE = "」』"
_SENT_TAIL = (
    "、。，,．.…‥・!?！？」』"  # 句末标点之后仍属于本句的收尾标号(含孤立右引号)
)
_SENT_CONT = set(
    "とだでをはがにのもっなかやゆりし"
)  # 」后续接词首字:という/みたい/など/って/と思った…
# 引号内句末符号到最近闭引号的距离达到该值,视为 OCR 漏闭引号(见 split_sents)
_QUOTE_MISS_GAP = 40


def split_sents(t: str) -> list[str]:
    # OCR 常把引号类型写错(『 写成 「、闭引号类型也乱),配对必须类型感知。
    # 一次栈扫描同时算出两套同源判据:
    # - broken_open:配不到同类型闭引号的开引号(OCR 漏闭)。不计入引号深度,
    #   其后的句末符号按引号外规则就地拆——段 11 那种外层漏闭、内层占用唯一
    #   闭引号的错乱就不会融成 118 字大段;合法嵌套(全部配对)深度照常,保留内层多句。
    # - orphan_close:配不到同类型开引号的闭引号(OCR 漏开)。不当中途分句点,
    #   否则「馬鹿」死ね」死刑」」会切出「死ね」「死刑」这类极短句。
    # 两套判据来自同一次配对,不会出现「深度说在引号内、漏闭说要拆」的分裂。
    _pair = {"「": "」", "『": "』"}
    _stack: list[int] = []
    broken_open: set[int] = set()
    orphan_close: set[int] = set()
    for i, ch in enumerate(t):
        if ch in _SENT_OPEN:
            _stack.append(i)
        elif ch in _SENT_CLOSE:
            # 找栈顶最近的、同类型未配对开引号
            k = len(_stack) - 1
            while k >= 0 and _pair.get(t[_stack[k]]) != ch:
                k -= 1
            if k >= 0:
                _stack.pop(k)
            else:
                orphan_close.add(i)
    broken_open = set(_stack)

    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for i, ch in enumerate(t):
        buf.append(ch)
        if ch in _SENT_OPEN and i not in broken_open:
            depth += 1
        elif ch in _SENT_CLOSE:
            # 多余闭引号(OCR 漏开):不减深度也不分句,否则「死ね」「死刑」被切出。
            # 有效配对的闭引号即使 depth<=0(前面刚拆过句)仍要往下走分句判定,
            # 否则 far 用例「行くぞ?あ」次だ。」的」被吞、次だ。黏上一段。
            if i in orphan_close:
                continue
            if depth > 0:
                depth -= 1
        if ch in _SENT_END:
            nxt = t[i + 1] if i + 1 < len(t) else ""
            if depth <= 0:
                do = bool(nxt) and nxt not in _SENT_END + _SENT_CLOSE
            else:
                # 引号内:两条判据都说明引号已被 OCR 漏闭,就地拆分
                # (引号内短叹句如"楽しみだな」"不拆):
                # a) 后续先出现新开引号(新说话人)再出现闭引号;
                # b) 该标点到最近闭引号还隔着 >= _QUOTE_MISS_GAP 字。
                rest = t[i + 1 :]
                io = min(
                    (j for j in (rest.find(c) for c in _SENT_OPEN) if j >= 0),
                    default=-1,
                )
                ic = min(
                    (j for j in (rest.find(c) for c in _SENT_CLOSE) if j >= 0),
                    default=-1,
                )
                far_from_close = len(rest) if ic < 0 else ic
                do = (
                    io >= 0 and (ic < 0 or io < ic)
                ) or far_from_close >= _QUOTE_MISS_GAP
            if do:
                parts.append("".join(buf))
                buf = []
                depth = 0  # 引号已断,后续深度重置
        elif ch in _SENT_CLOSE and depth <= 0:
            nxt = t[i + 1] if i + 1 < len(t) else ""
            # 紧跟句末标点时不断开:留给标点自身的判定(含「。」「」。」这类双标点)
            if nxt not in _SENT_CONT and nxt not in _SENT_END:
                parts.append("".join(buf))
                buf = []
    if buf:
        parts.append("".join(buf))
    # 收尾标号并入前一句:「あ」。 拆出的"。"、「あ」！次。 拆出的"！"都不是独立句子
    merged: list[str] = []
    for p in parts:
        core = p.strip()
        if merged and core and all(c in _SENT_TAIL for c in core):
            merged[-1] += p
        else:
            merged.append(p)
    return [p for p in merged if p.strip()]


def is_untranslated(text: str) -> bool:
    """判断一段译文是否为未译占位标记(或为空)。"""
    return not text or text.strip() == UNTRANSLATED_MARK


# 模型把拒绝语当译文返回(内容审查提示混进译文,中英文变体)时的特征,视为无效译文
import re as _re

_JUNK_PAT = _re.compile(
    r"the request was rejected|high risk|content[_ ]?filter|safety system"
    r"|无法翻译|无法协助|不能翻译|不能协助|拒绝翻译"
    r"|提供(其他|不含|别的)(文本|内容)"
    r"|can('?)t (assist|help|translate)|unable to (assist|help|translate)",
    _re.IGNORECASE,
)


def is_junk_tr(text: str) -> bool:
    """判断译文里是否混入了模型拒绝语(如 'The request was rejected...')。"""
    return bool(text) and bool(_JUNK_PAT.search(text))


def is_bad_tr(text: str) -> bool:
    """无效译文 = 未译占位(或空)、含 NUL、混入拒绝语、或整段就是 [[原文]] 占位。

    占位判据必须锚定整段:长文模式的失败句拼回来是 `[[原句]]`/`[[原句]][[原句]]`,
    整段只由 [[...]] 块构成;而正常译文里偶尔也会出现双方括号(模型漏改的注释、
    用户手工写的注),用 `re.search` 匹配句中任意 `[[..]]` 会把这类好译文判废,
    长文模式逐句全废后退回整条 [[原文]],译文丢失并反复重翻。"""
    if not text or not text.strip():
        return True
    if "\x00" in text:
        return True  # NUL 混进译文写进 ASS 会让渲染器截断/乱码
    if is_untranslated(text) or is_junk_tr(text):
        return True
    # 整段只由占位块([[..]])与空白构成才算占位
    return _PLACEHOLDER_ONLY.fullmatch(text.strip()) is not None


# 整段仅由 [[...]] 占位块(可多块相连)构成:失败句拼回后的形式
_PLACEHOLDER_ONLY = _re.compile(r"(?:\[\[.+?\]\])+")

_QUOT_PUNCT = _re.compile(r"[\s，。、！？：；…—·,.!?;:~()（）\[\]{}「」『』\"']")


def _normalize_quotes(text: str) -> str:
    """把译文里的引号统一换成中文直角引号:双引号("、“、”)→「」,单引号('、‘、’)→『』。

    弯引号自带方向直接映射;直引号按上下文判断开/闭(贴着词尾、后面是
    空白/标点/串尾 → 闭;贴着词头 → 开),判断不了才回退开闭交替。
    纯交替法在 AI 漏写一个引号(奇数个)时会让后续全部串位。"""

    def _is_word(ch: str) -> bool:
        return bool(ch) and not ch.isspace() and not _QUOT_PUNCT.match(ch)

    out: list[str] = []
    dq_open, sq_open = True, True  # 直引号回退用的交替状态
    for i, ch in enumerate(text):
        if ch == "“":
            out.append("「")
        elif ch == "”":
            out.append("」")
        elif ch == "‘":
            out.append("『")
        elif ch == "’":
            out.append("』")
        elif ch in ('"', "'"):
            prev = text[i - 1] if i else ""
            nxt = text[i + 1] if i + 1 < len(text) else ""
            prev_word, nxt_word = _is_word(prev), _is_word(nxt)
            if prev_word and not nxt_word:
                opn = False  # 词尾之后 → 闭引号
            elif nxt_word and not prev_word:
                opn = True  # 词头之前 → 开引号
            else:
                opn = dq_open if ch == '"' else sq_open  # 判断不了,交替回退
            if ch == '"':
                out.append("「" if opn else "」")
                dq_open = not opn
            else:
                out.append("『" if opn else "』")
                sq_open = not opn
        else:
            out.append(ch)
    return "".join(out)


def write_segments(
    segments: list[Segment],
    path: Path,
    *,
    comment: str | None = None,
    long: bool | None = None,
) -> None:
    """segments 与翻译元信息(comment)合写进同一个 JSON。

    结构:{"segments": [...], "comment": ..., "long": ...},comment 是视频描述,
    long 记录上次翻译是否为长文模式(None=不写该键,保持原文件不变)。
    每段带 tr(译文)快照,重跑时免重翻。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "segments": [
            {
                "start": s.start,
                "end": s.end,
                "text": s.text,
                **({"tr": _normalize_quotes(s.tr)} if s.tr else {}),
            }
            for s in segments
        ],
        "comment": comment,
    }
    if long is not None:
        data["long"] = long
    utils.atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def read_segments(path: Path) -> list[Segment]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        Segment(d["start"], d["end"], d["text"], tr=d.get("tr"))
        for d in data["segments"]
    ]


def read_meta(path: Path) -> dict:
    """读 segments.json 里的翻译元信息(comment)。文件缺失返回空。"""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"comment": data.get("comment"), "long": data.get("long")}


def is_symbol_only(text: str) -> bool:
    """原文是否只由符号/标点构成(无任何文字、数字字符),如「!!」「……」——不必送翻。"""
    import unicodedata

    return bool(text) and not any(
        unicodedata.category(ch)[0] in ("L", "N") for ch in text if not ch.isspace()
    )


def write_meta(path: Path, *, long: bool | None = None) -> None:
    """只更新 segments.json 的元信息键(如 long),不动段落内容;文件不存在则忽略。"""
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    if long is not None:
        data["long"] = long
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def pending_texts(segments: list[Segment], cache: TranslationCache) -> list[str]:
    """全局去重、且还没有译文的原文(段上无 tr 且缓存未命中),保持首次出现顺序。
    纯符号原文(如「!!」)不送翻,直接按原样记为译文。"""
    seen: list[str] = []
    for s in segments:
        if not s.text:
            continue
        if s.tr and not is_bad_tr(s.tr):
            continue  # 段上已有有效译文
        if is_symbol_only(s.text):
            s.tr = s.text  # 符号串原样通过,不算未译
            continue
        if s.text not in seen and cache.get(s.text) is None:
            seen.append(s.text)
    return seen


def resolve(segments: list[Segment], cache: TranslationCache) -> list[str]:
    """按段序返回每段译文(空串=无译文,渲染时跳过)。优先段上快照的 tr
    (用户在调整器里编辑后最新),其次翻译缓存;只跳过空/[[未译]]占位,
    混入拒绝语的译文照常渲染(是否重翻是翻译侧的事,渲染侧不负责丢弃)。
    必须与段一一对应,不能用原文文本做字典键:重复原文段会被后段覆盖,
    渲染出张冠李戴的字幕。"""
    out: list[str] = []
    for s in segments:
        cand = ""
        for c in (s.tr, cache.get(s.text)):
            if c and not is_untranslated(c):
                cand = c
                break
        out.append(cand)
    return out
