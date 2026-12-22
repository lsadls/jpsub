"""screens.json 中心数据层:屏与子项段落读写。程序不发任何网络请求。

唯一字幕数据文件是 `.jpsub/screens.json`:屏带可见区间(start/end)与拆句前整屏
原文(text,可选),子项 Segment 是当前字幕条目(text/tr)。OCR 链路每屏一条整段,
长文/视觉整读拆句后每屏多个子项;`text` 就是还原基线,不再有 segments.orig.json。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import utils
from .segment import Segment


# 未译占位标记只有一种形态:`[[原句]]`——把原句回显在双方括号里。
# AI 未返回译文(内容审查拦截、单批失败、缺行)或用户点「标为未译」时 tr 记为该值:
# 不进缓存、不参与渲染,调整器里橙色显示,续翻会重翻该句。
# 不再有第二种写法(旧的 [[未译]] 与 [[原文]] 并存会让「是占位还是原文」无法判定)。
def orig_mark(src: str) -> str:
    """未译占位:`[[原句]]`。占位内回显原句,人一眼看出缺的是哪句。"""
    return f"[[{src}]]"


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
# 闭引号后虽以 _SENT_CONT 的字开头、实为新句开头的词(「」もしかして…/「」とにかく…)。
# 只看单字会把「も」当成助词,把整条 83 字长句黏住不拆。
_CONT_NEW_SENT = (
    "もしか",
    "もはや",
    "もちろん",
    "もっとも",
    "もどか",
    "とにかく",
    "ともかく",
    "ところが",
    "とても",
    "ときどき",
    "とんでも",
    "とりあえず",
    "とっく",
    "だから",
    "だけど",
    "だって",
    "だが",
    "でも",
    "です",
    "ます",
)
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
            # 段尾闭引号(nxt 为空)要拆:空串是任何字符串的子串,直接 `nxt in _SENT_END`
            # 会把「叙述「台词」」整条黏住不切
            cont = (
                bool(nxt)
                and nxt in _SENT_CONT
                and not t[i + 1 :].startswith(_CONT_NEW_SENT)
            )
            endish = bool(nxt) and nxt in _SENT_END
            if not cont and not endish:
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
    return split_long([p for p in merged if p.strip()])


# 碎句合并阈值:短于 4 字的句子不单独成字幕(「マジ?」「えっ。」3 字一闪而过,
# 观众来不及读),并入相邻句;合并后超过 MERGE_MAX_CHARS 时宁可仍分开也不造超长句。
# 阈值取 4 而不是更大:「今日は。」这种 4 字整句是正常的短台词,不该被并掉。
MERGE_MIN_CHARS = 4
MERGE_MAX_CHARS = 26

# 无句末符号的长句(逗号长句、列举句)按「、」二次切分,每段不超过该字数。
# 与 merge_short_sents 的上限同源:合并的边界就是拆分的边界,避免一边并一边拆。
LONG_CUT_MAX = MERGE_MAX_CHARS
_LONG_CUT = "、，,"


def split_long(parts: list[str]) -> list[str]:
    """把没有句末符号却超过 LONG_CUT_MAX 字的长句按引号外的逗号二次切分。

    split_sents 只认句末符号,「、」串起来的列举句/嵌套说明一个句号都没有,
    整屏 80~170 字留成一条字幕(实测 1:17 那条 83 字)。切点只在引号外,
    贪心取不超上限的最右逗号;段内没有可用逗号时原样保留(宁长不猜)。
    切出的短段由 merge_short_sents 兜底并回。
    """
    out: list[str] = []
    for part in parts:
        out.extend(_cut_long(part))
    return out


def _cut_long(part: str) -> list[str]:
    if len(part.strip()) <= LONG_CUT_MAX:
        return [part]
    cuts: list[int] = []
    depth = 0
    for i, ch in enumerate(part):
        if ch in _SENT_OPEN:
            # 引号前也是切点:长句里「叙述「台词」」黏成一整条时,台词要能独立成段
            if depth <= 0 and i > 0:
                cuts.append(i)
            depth += 1
        elif ch in _SENT_CLOSE:
            depth = max(0, depth - 1)
        elif ch in _LONG_CUT and depth <= 0:
            cuts.append(i + 1)
    if not cuts:
        return [part]
    out: list[str] = []
    start = 0
    while len(part) - start > LONG_CUT_MAX:
        rest = [c for c in cuts if c > start]
        if not rest:
            break
        # 切点要留够前段字数(与 merge_short_sents 的下限同源),否则「とりあえず、」
        # 这种 6 字碎段会单独占一条字幕
        fit = [
            c
            for c in rest
            if c - start <= LONG_CUT_MAX and c - start >= MERGE_MIN_CHARS
        ]
        pick = max(fit) if fit else min(rest)
        out.append(part[start:pick])
        start = pick
    out.append(part[start:])
    return out


def merge_short_sents(parts: list[str]) -> list[str]:
    """把过短的句子并入相邻句:逐句单独成字幕时「真的吗?」「那是邀请?」这类
    两三字的句子一闪而过,读不了也翻译不好。

    每轮取最短的一句,并入「合并后更短」的那一侧邻居(优先前一句:前句多已带
    句末停顿,后句往往才是真正的新句);两侧都会超过 MERGE_MAX_CHARS 时仍并入
    较短的一侧,避免短句永远留着。顺序与文字都不改,只减少句数。"""
    out = [p for p in parts if p.strip()]
    while len(out) > 1:
        i = min(range(len(out)), key=lambda k: len(out[k].strip()))
        if len(out[i].strip()) >= MERGE_MIN_CHARS:
            break
        prev_i, next_i = i - 1, i + 1
        cands = [k for k in (prev_i, next_i) if 0 <= k < len(out)]
        roomy = [k for k in cands if len(out[k]) + len(out[i]) <= MERGE_MAX_CHARS]
        pick = min(roomy or cands, key=lambda k: len(out[k]))
        if pick < i:  # 并入前句:短句接在前句尾,删掉自己
            out[pick] += out[i]
            del out[i]
        else:  # 并入后句:后句接到短句后面,短句位置保留合并结果
            out[i] += out[pick]
            del out[pick]
    return out


# 中文译文句末符号:全角 。！？ 与半角 !?,以及省略号 …/‥。连续两个 …
# 由下面的收尾吞并解决,不会切出孤立的单点;闭引号复用日文侧的 _SENT_CLOSE。
_TR_END = "。！？!?…‥"


def split_tr(tr: str, *, commas: bool = False) -> list[str]:
    """把一条中文译文按中文句末切成单句,碎标点并入前句,不产生空串。

    与 split_sents 语义对齐(同一套收尾标号与碎标点合并规则),但作用于译文:
    句末符号后紧跟的收尾标号(更多句末标点、闭引号)归本句;只由标点构成的
    片段与尾部空白并入前一句,故切出的句子拼接回原文;译文句数必须与原文
    句数严格相等才可用(见 split_translated)。

    commas=True 时同时在中文逗号/顿号后切:原文被 split_long 按「、」切成长句
    子段时,译文也要切出对应原子才能对齐(切点落进引号内的由 _quote_atoms 合并)。
    """
    if not tr or not tr.strip():
        return []
    parts: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(tr):
        ch = tr[i]
        buf.append(ch)
        if ch in _TR_END:
            j = i + 1
            while j < len(tr) and (tr[j] in _TR_END or tr[j] in _SENT_CLOSE):
                buf.append(tr[j])
                j += 1
            parts.append("".join(buf))
            buf = []
            i = j
        elif commas and ch in _LONG_CUT + "；;":
            parts.append("".join(buf))
            buf = []
            i += 1
        else:
            i += 1
    if buf:
        parts.append("".join(buf))
    merged: list[str] = []
    for part in parts:
        core = part.strip()
        # 纯空白与碎标点都并入前句:既不留空句,也保证 "".join(split_tr(tr)) == tr
        if merged and (not core or all(c in _SENT_TAIL for c in core)):
            merged[-1] += part
        else:
            merged.append(part)
    return merged


def is_placeholder(text: str) -> bool:
    """整段只由 [[..]] 占位块(可多块相连)构成。"""
    return bool(text) and _PLACEHOLDER_ONLY.fullmatch(text.strip()) is not None


def is_untranslated(text: str) -> bool:
    """判断一段译文是否为未译(空,或整段就是占位块)。"""
    return not text or not text.strip() or is_placeholder(text)


def has_own_placeholder(text: str, src: str) -> bool:
    """译文里是否夹着属于这条原文的占位块(如「译甲[[マジ?]]译乙」)。

    只认占位块内容等于该条原文或它的一句:模型漏改的注释、用户手写的
    `[[重要]]` 不会被误判成占位。"""
    if not text or "[[" not in text or not src:
        return False
    sents = set(split_sents(src)) | {src, src.strip()}
    return any(m.group(1).strip() in sents for m in _PH_BLOCK.finditer(text))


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


def is_bad_tr(text: str, src: str | None = None) -> bool:
    """无效译文 = 未译占位(或空)、含 NUL、混入拒绝语、或夹着本条原文的占位块。

    占位判据分两层:整段只由 [[...]] 块构成(长文失败句拼回的形式)一律判废;
    传入 src 时还查句中夹带的占位块是否等于该条原文/它的一句——长文模式
    单句失败拼回「译甲[[マジ?]]译乙」这种混合串,只靠整段判据会当成已翻译,
    续翻永远不补。而正常译文里偶尔出现的双方括号(模型漏改的注释、用户手工
    写的注)因为内容不等于原文,不会被误判。"""
    if not text or not text.strip():
        return True
    if "\x00" in text:
        return True  # NUL 混进译文写进 ASS 会让渲染器截断/乱码
    if is_untranslated(text) or is_junk_tr(text):
        return True
    return has_own_placeholder(text, src or "")


# 整段仅由 [[...]] 占位块(可多块相连)构成:失败句拼回后的形式
_PLACEHOLDER_ONLY = _re.compile(r"(?:\[\[.+?\]\])+")
# 单个占位块;内容用来判断它是不是本条原文
_PH_BLOCK = _re.compile(r"\[\[(.+?)\]\]")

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


@dataclass
class Screen:
    """一屏字幕的结构:屏自己带可视区间(start/end),单个字幕是它的子项。

    `text` 是拆句前的整屏原文(OCR 链路写,供 --no-long 换回整条与还原基线);
    视觉整读模型只给单句,拼不回整条,`text` 为 None。"""

    start: float
    end: float
    segments: list[Segment]
    text: str | None = None


def read_fps(path: Path) -> float | None:
    """读 screens.json 顶层的抽帧间隔 fps(识别时写入);文件不存在/坏/没有则 None。"""
    try:
        fps = json.loads(Path(path).read_text(encoding="utf-8")).get("fps")
    except OSError, ValueError, TypeError, AttributeError:
        return None
    try:
        v = float(fps)
    except TypeError, ValueError:
        return None
    return v if v > 0 else None


def write_screens(
    screens: list[Screen], path: Path, *, fps: float | None = None
) -> None:
    """写屏结构 JSON:{"screens": [{"start", "end", "text"?, "segments": [...]}]}。

    子项按开始时间稳定排序(显示顺序只由时间决定);原子写。
    顶层 `fps` 是本次识别用的抽帧间隔(打码时间余量要按它算):不传时保留旧文件
    里的值,所以写回译文/拆句的调用方不必各自记着带。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fps_val = fps if fps is not None else read_fps(path)
    data: dict = {
        "screens": [
            {
                "start": sc.start,
                "end": sc.end,
                **({"text": sc.text} if sc.text else {}),
                "segments": [
                    {
                        "start": s.start,
                        "end": s.end,
                        "text": s.text,
                        **({"tr": _normalize_quotes(s.tr)} if s.tr else {}),
                    }
                    for s in sorted(sc.segments, key=lambda x: x.start)
                ],
            }
            for sc in screens
        ]
    }
    if fps_val:
        data["fps"] = fps_val
    utils.atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def _load_plain_segments(path: Path) -> list[Segment]:
    """读旧版整段 JSON(文件级 {"segments": [...]});迁移用。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("segments") if isinstance(data, dict) else data
    return [
        Segment(float(d["start"]), float(d["end"]), d["text"], tr=d.get("tr"))
        for d in items or []
    ]


def read_screens(path: Path) -> list[Screen]:
    """读屏结构 JSON;损坏时抛 ValueError/KeyError/TypeError 或 OSError。

    `path` 不存在但同目录有旧版 `.jpsub/segments.json` 时一次性迁移:旧 long=true
    且有 `segments.orig.json` 则每屏 = 一条 orig(带 text);否则每段一屏;
    comment 写进 `comment.txt`;写出 screens.json 后删掉旧文件。两个都没有时抛
    FileNotFoundError。"""
    path = Path(path)
    if not path.exists():
        hidden = path.parent
        old = hidden / "segments.json"
        if not old.exists():
            raise FileNotFoundError(path)
        screens = _migrate_legacy(old, hidden)
        write_screens(screens, path)
        old.unlink(missing_ok=True)
        (hidden / "segments.orig.json").unlink(missing_ok=True)
        return screens
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        Screen(
            float(d["start"]),
            float(d["end"]),
            [
                Segment(x["start"], x["end"], x["text"], tr=x.get("tr"))
                for x in d.get("segments") or []
            ],
            text=d.get("text"),
        )
        for d in data["screens"]
    ]


def _migrate_legacy(old: Path, hidden: Path) -> list[Screen]:
    """旧 segments.json(+segments.orig.json)一次性迁移成屏结构(仅内存,删除由调用方做)。"""
    data = json.loads(old.read_text(encoding="utf-8"))
    segs = [
        Segment(d["start"], d["end"], d["text"], tr=d.get("tr"))
        for d in data.get("segments") or []
    ]
    comment = data.get("comment")
    comment_file = hidden / "comment.txt"
    if comment and not comment_file.exists():
        comment_file.write_text(comment, encoding="utf-8")
    orig_file = hidden / "segments.orig.json"
    orig: list[Segment] = []
    if data.get("long") and orig_file.exists():
        try:
            orig = _load_plain_segments(orig_file)
        except OSError, ValueError, KeyError, TypeError:
            orig = []
    if not orig:
        return wrap_segments(segs)
    bases = [Screen(o.start, o.end, [], text=o.text) for o in orig]
    return regroup(bases, segs)


def flatten(screens: list[Screen]) -> list[Segment]:
    """按屏序收集子项引用(改子项的 tr 即改屏内子项),供渲染/翻译/打码。"""
    return [s for sc in screens for s in sc.segments]


def wrap_segments(segs: list[Segment]) -> list[Screen]:
    """OCR 识别/导入字幕:每段一屏,text = 段原文,1 个子项。"""
    return [Screen(s.start, s.end, [s], text=s.text) for s in segs]


def regroup(old: list[Screen], segs: list[Segment]) -> list[Screen]:
    """把新段列表按「与旧屏重叠最长」归回旧屏。

    旧屏保留 start/end/text;没有子项的屏丢弃;与任何旧屏都无正重叠的新段自带
    一屏(text=None)。输出按屏 start 稳定排序(同起点时旧屏在前)。"""
    buckets: list[list[Segment]] = [[] for _ in old]
    alone: list[Segment] = []
    for seg in segs:
        best_i, best_ov = -1, 0.0
        for i, sc in enumerate(old):
            ov = min(seg.end, sc.end) - max(seg.start, sc.start)
            if ov > best_ov:
                best_i, best_ov = i, ov
        if best_i < 0:
            alone.append(seg)
        else:
            buckets[best_i].append(seg)
    out = [
        Screen(sc.start, sc.end, sorted(kids, key=lambda x: x.start), text=sc.text)
        for sc, kids in zip(old, buckets)
        if kids
    ]
    out += [Screen(s.start, s.end, [s], text=None) for s in alone]
    out.sort(key=lambda sc: sc.start)
    return out


def is_split(screens: list[Screen]) -> bool:
    """是否拆过句:任一屏有多个子项(长文/视觉整读产物)。"""
    return any(len(sc.segments) > 1 for sc in screens)


def read_segments(path: Path) -> list[Segment]:
    """兼容旧调用方:按屏序展平成段列表(= flatten(read_screens(path)))。"""
    return flatten(read_screens(path))


def write_segments(segments: list[Segment], path: Path) -> None:
    """按段列表写 screens.json(无元信息键)。

    已有 screens.json → regroup(保留旧屏 start/end/text,子项按重叠归属);
    没有旧文件(导入字幕等) → 每段一屏 text=段原文。"""
    path = Path(path)
    old = read_screens(path) if path.exists() else []
    write_screens(regroup(old, segments) if old else wrap_segments(segments), path)


def is_symbol_only(text: str) -> bool:
    """原文是否只由符号/标点构成(无任何文字、数字字符),如「!!」「……」——不必送翻。"""
    import unicodedata

    return bool(text) and not any(
        unicodedata.category(ch)[0] in ("L", "N") for ch in text if not ch.isspace()
    )


def pending_texts(segments: list[Segment]) -> list[str]:
    """全局去重、且还没有译文的原文(子项上没有有效 tr),保持首次出现顺序。

    判据只看权威数据(screens.json 的子项 tr):没有独立翻译缓存,「谁待翻」就只
    取决于 screens.json。纯符号原文(如「!!」)不送翻,直接按原样记为译文。"""
    seen: list[str] = []
    for s in segments:
        if not s.text:
            continue
        if s.tr and not is_bad_tr(s.tr, s.text):
            continue  # 段上已有有效译文
        if is_symbol_only(s.text):
            s.tr = s.text  # 符号串原样通过,不算未译
            continue
        if s.text not in seen:
            seen.append(s.text)
    return seen


def resolve(segments: list[Segment]) -> list[str]:
    """按段序返回每段译文(空串=无译文,渲染时跳过)。只认段上的 tr——它是唯一
    译文来源(译文编辑器改的也是它);只跳过空/[[原句]]占位,
    混入拒绝语的译文照常渲染(是否重翻是翻译侧的事,渲染侧不负责丢弃)。
    必须与段一一对应,不能用原文文本做字典键:重复原文段会被后段覆盖,
    渲染出张冠李戴的字幕。"""
    out: list[str] = []
    for s in segments:
        c = s.tr or ""
        ok = c and not is_untranslated(c) and not has_own_placeholder(c, s.text)
        out.append(c if ok else "")
    return out
