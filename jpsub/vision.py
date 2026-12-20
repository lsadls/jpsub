"""视觉整读工作流:关键帧逐帧送视觉模型,在一个对话里按顺序读图并直接产出原文+译文。

与「百度 OCR → 文本翻译」并列的另一条链路:算法选完关键帧后不送 OCR,而是把关键帧
按顺序一帧一张图发给视觉模型,由模型一次给出日文原文与中文译文。

为什么这么做(与 OCR 路线相比的取舍):
- 识别准确率:模型能靠上下文与剧情推断糊掉的小字,不必逐帧硬认;
- 一致性:整篇在同一对话里,人物称呼、术语、语气不会前后漂;
- 代价:视觉 token 比文本贵一个量级(实测 ≈ 像素/1000,640x360 帧约 230 token/帧),
  只适合「准确率优先」的素材,见 docs/vision.md。

为什么一帧一张图、不拼图(2026-11 实测本机端点):
- 视觉按图像 token 计费,不按张数/次数:0.077MP 小图 ≈ 87 token/张,2.6MP ≈ 2668 token;
- 5 帧拼一张 640x800 花 597 token,同样 5 帧分 5 张只要 500 token —— 拼图的编号带与
  分隔带纯属白花 token,且拼得越多每帧有效像素越低,小字越糊;
- 一次请求带多张图仍然划算:系统提示词与对话上下文只发一次,请求数少了,前缀开销摊薄。
故:每帧原图直送,同一对话里分批(默认每批 VISION_FRAMES_PER_REQUEST 帧)按顺序读,
需要速度时可开 VISION_CONCURRENCY 个对话,各自负责连续的一段。

图片上限(2026-11 查证/实测,配置项在 settings.VISION_*):
- 本机端点实测:单请求 80 张 640x120 图正常;像素上限未触发(2.6MP 单图正常)。
- OpenAI 兼容端点:单图 ≤ 20MB、单请求 ≤ 500 张 / ≤ 50MB 图像字节。
  见 https://platform.openai.com/docs/guides/images
- 阿里云百炼千问视觉:base64 图像列表 ≤ 250 张;单图 base64 字符串 ≤ 10MB;
  qwen3-vl 像素上限 16,777,216,max_pixels 默认 2,621,440;建议 8K 内。
  见 https://help.aliyun.com/zh/model-studio/vision
默认值取各家交集里偏保守的一档,按实际模型在 .env 里调大即可。
"""

from __future__ import annotations

import base64
import io
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import ai, settings, utils

# 一帧一张图:超过单帧上限才重编码(多数帧原字节直送,零损耗零耗时)
# 输出标记用单字母 S/T/0(比「原/译/空」省 token);旧汉字标记照旧认
_SRC_FIELD = re.compile(r"^\s*(?:原|原文|src|ja|jp|s)\s*[:：]\s*(.*)$", re.IGNORECASE)
_TR_FIELD = re.compile(r"^\s*(?:译|译文|中文|tr|zh|t)\s*[:：]\s*(.*)$", re.IGNORECASE)
# 「这一帧没有字幕」:单行占位,块数与帧数对齐全靠它
_EMPTY_LINE = re.compile(
    r"^\s*(?:空|空帧|无字幕|0|\(空\)|（空）|\(无字幕\)|（无字幕）)\s*$"
)
# 模型偶尔把帧号/序号单独写一行(第 3 帧、#3、[3]、3.、3)或画分隔线。它不是字幕
# 内容,而且应切开相邻块:块数不对时模型常在块间补编号而不留空行
_INDEX_LINE = re.compile(
    r"^\s*(?:(?:#{1,2}\s*)?第?\s*\d+\s*帧?|\[\s*\d+\s*\]"
    r"|[（(]\s*\d+\s*[)）]|\d+\s*[.、)）]|[1-9]\d*)\s*$"
)
_SEP_LINE = re.compile(r"^\s*(?:[-*=_—–]{3,})\s*$")
_FENCE_LINE = re.compile(r"^\s*```")
# 字段行前面的编号前缀(「1. S:あ」「[2] 原:い」):剥掉再认栏名,别让整行内容丢掉
_INDEX_PREFIX = re.compile(
    r"^\s*(?:"
    r"#{1,2}\s*\d+\s*[.:：]?"
    r"|第\s*\d+\s*帧\s*[.:：]?"
    r"|\[\s*\d+\s*\]\s*[.:：]?"
    r"|[（(]\s*\d+\s*[)）]\s*[.:：]?"
    r"|\d+\s*[.、)）:：|｜\-—]\s*"
    r"|\d+\s+"
    r")"
)
# 译文栏里写这些,模型的意思是「跟上一条一样」,不是「没有字幕」(实测同一个字幕持续多帧时会这么写)
_DUP_TR = {
    "空",
    "同上",
    "(同上)",
    "（同上）",
    "↑",
    "〃",
    "-",
    "—",
    "…",
    "……",
    "同前",
    "（同前）",
}


@dataclass(frozen=True)
class Frame:
    """一帧待读图片:原图直送(未超上限)或已缩放重编码的 JPEG。"""

    path: Path
    data: bytes
    width: int
    height: int
    resized: bool

    def data_url(self) -> str:
        return "data:image/jpeg;base64," + base64.b64encode(self.data).decode()


# ---------- 帧编码 ----------


def load_frame(
    path: Path,
    *,
    max_side: int | None = None,
    max_bytes: int | None = None,
    quality: int | None = None,
) -> Frame:
    """读一帧为可发送的图片:未超上限就用原字节(不重编码),超了才缩放/降质量。"""
    max_side = settings.VISION_MAX_SIDE if max_side is None else max_side
    max_bytes = settings.VISION_MAX_BYTES if max_bytes is None else max_bytes
    quality = settings.VISION_QUALITY if quality is None else quality
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw)) as im0:
        w, h = im0.size
        if (
            path.suffix.lower() in (".jpg", ".jpeg")
            and max(w, h) <= max_side
            and len(raw) <= max_bytes
        ):
            return Frame(path, raw, w, h, False)
        im = im0.convert("RGB")
        scale = min(1.0, max_side / max(w, h))
        if scale < 1.0:
            im = im.resize(
                (max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS
            )
        q = quality
        while True:
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q, optimize=True)
            data = buf.getvalue()
            if len(data) <= max_bytes or q <= 60 or im.width <= 320:
                break
            q -= 10
        if len(data) > max_bytes:  # 降质量到 60 仍超:缩画布再试(极端情况)
            im = im.resize(
                (max(1, int(im.width * 0.8)), max(1, int(im.height * 0.8))),
                Image.LANCZOS,
            )
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=q, optimize=True)
            data = buf.getvalue()
        return Frame(path, data, im.width, im.height, True)


# ---------- 提示词 ----------


def _vision_prompt_path(prompt_file: str | None = None) -> Path:
    """读图提示词文件:settings.VISION_PROMPT_FILE,相对程序根解析。"""
    p = Path(
        prompt_file or settings.VISION_PROMPT_FILE or "prompts/vision.txt"
    ).expanduser()
    return p if p.is_absolute() else settings.program_root() / p


def _vision_prompt_text(src: str, tgt: str) -> str:
    """读图提示词:缺失直接报错,不回退内置副本(与翻译提示词同规矩)。"""
    p = _vision_prompt_path()
    if not p.is_file():
        raise FileNotFoundError(
            f"找不到读图提示词文件:{p};把 prompts/vision.txt 放回程序根,"
            "或用 .env 的 VISION_PROMPT_FILE 指定(程序根="
            f"{settings.program_root()})"
        )
    return p.read_text(encoding="utf-8").replace("{src}", src).replace("{tgt}", tgt)


def system_prompt(
    *,
    comment: str | None = None,
    glossary: dict[str, str] | None = None,
    prompt_file: str | None = None,
    src_lang: str | None = None,
    to_lang: str | None = None,
    tags: str | None = None,
) -> str:
    """读图模式的系统提示词:翻译提示词 + 追加的读图提示词 + 背景/术语。

    读图提示词是「插入到当前翻译提示词后面」的一节,由它改写输入/输出契约
    (输入是按顺序的截图、每张图一个块),翻译规则(不调序、引号、术语、口语化)
    继续沿用上面那份。
    """
    src = settings.lang_name(src_lang or settings.SOURCE_LANG)
    tgt = to_lang or settings.TARGET_LANG
    parts = [
        ai.system_prompt(src_lang, to_lang, prompt_file),
        _vision_prompt_text(src, tgt),
    ]
    if comment:
        parts.append(
            f"# 视频背景\n{comment}\n用词与语气据此贴近背景,但不改变上面的输出契约。"
        )
    if tags:
        parts.append(ai.tag_note(tags).strip())
    if glossary:
        # 读图模式没法像文本翻译那样在原文里预替换 ⟦术语⟧(原文在图片里),
        # 只能把对照表整表交给模型,要求逐条照用
        lines = "\n".join(f"{k} = {v}" for k, v in glossary.items())
        parts.append(
            "# 术语表(优先级高于上面所有规则)\n"
            f"下列{src}词必须按给定译法输出,全篇一致,禁止改写或回译:\n" + lines
        )
    return "\n\n".join(p for p in parts if p)


def _batch_note(n: int, first: int, total: int) -> str:
    """这一批的说明:只讲清「几张图、从第几帧开始」,不用图内编号(顺序即帧序)。"""
    if n == 1:
        return (
            f"这是第 {first}/{total} 帧(只 1 张图)。"
            "按上面的读图模式输出:有字幕就按句输出 S:/T: 组,没有字幕就一行 0。"
        )
    return (
        f"接着来 {n} 张图,是第 {first}–{first + n - 1} 帧(共 {total} 帧),按顺序读。"
        "每张图输出一个块(块内按句一组 S:/T:,没有字幕就一行 0),"
        "块与块之间空一行,块数与图片张数必须相等。"
    )


# ---------- 回复解析 ----------


def _strip_field_prefix(line: str) -> str:
    """去掉字段行前的帧号前缀(只在不剥就认不出 S:/T: 时做)。"""
    m = _INDEX_PREFIX.match(line)
    if not m:
        return line
    rest = line[m.end() :]
    return rest if _SRC_FIELD.match(rest) or _TR_FIELD.match(rest) else line


def parse_blocks(reply: str, count: int) -> list[list[tuple[str, str]]] | None:
    """把回复解析成与图片一一对应的列表:每张图一个句对列表(空列表=这一帧没有字幕)。

    一帧一块、块间空行;块内按句可以有多组「S:/T:」(画面一屏多句时由模型拆开)。
    顺序即帧序:模型不需要写帧号,靠「每张图一个块」对齐。块数不等于 count 时返回
    None(调用方重问或拆半重试),绝不按位置硬贴 —— 少一块会让后面所有帧错位,
    比缺这几帧严重得多。
    """
    blocks: list[list[list[str]]] = []  # 每块:[[原文, 译文], ...]
    sents: list[list[str]] = []
    cur: list[str] | None = None
    in_block = False
    has_marker = False  # 块内出现过 S:/T:/0 才算一帧;只有解释文字不算块

    def flush() -> None:
        nonlocal sents, cur, in_block, has_marker
        if not in_block:
            return
        if has_marker:
            blocks.append(
                [s for s in sents if (s[0] or "").strip() or (s[1] or "").strip()]
            )
        sents, cur, in_block, has_marker = [], None, False, False

    for raw in reply.splitlines():
        if _FENCE_LINE.match(raw):
            flush()
            continue
        line = raw.strip().strip("`").strip()
        if not line:
            flush()
            continue
        if _SEP_LINE.match(line):
            flush()
            continue
        if _EMPTY_LINE.match(line):
            in_block = True
            has_marker = True
            continue  # 「空」块:块内不收集句,flush 时自然是空列表
        if _INDEX_LINE.match(line):  # 单行帧号/序号:当块边界丢掉
            flush()
            continue
        line = _strip_field_prefix(line)
        in_block = True
        m = _SRC_FIELD.match(line)
        if m:
            has_marker = True
            if cur is not None and cur[1] and not cur[0]:  # 模型先写了译文:补回同一句
                cur[0] = m.group(1).strip()
            else:
                cur = [m.group(1).strip(), ""]
                sents.append(cur)
            continue
        m = _TR_FIELD.match(line)
        if m:
            has_marker = True
            if cur is None:  # 先出译文(模型偶尔调换):补一句
                cur = ["", ""]
                sents.append(cur)
            cur[1] = m.group(1).strip()
            continue
        # 无前缀续行:接在已有内容的栏后面(优先译文,其次原文)
        if cur is None:
            continue
        if cur[1]:
            cur[1] += line
        elif cur[0]:
            cur[0] += line
    flush()
    if len(blocks) != count:
        return None
    # 相邻帧字幕常一模一样(同一句持续好几秒):模型会偷懒在译文栏写「空/同上」,
    # 那表示「同上一条」,照抄上一句译文即可 —— 绝不因此丢字幕
    out: list[list[tuple[str, str]]] = []
    prev: tuple[str, str] | None = None
    for pairs in blocks:
        got: list[tuple[str, str]] = []
        for src, tr in pairs:
            if tr.strip() in _DUP_TR:
                tr = ""
            if not tr and prev and prev[0] == src:
                tr = prev[1]
            item = (src, tr)
            got.append(item)
            prev = item
        out.append(got)
    return out


def _clean_tr(tr: str, zh_out: bool) -> str:
    """译文清理:去掉模型残留的术语标记,中文目标语统一标点。"""
    tr = tr.replace("⟦", "").replace("⟧", "").strip()
    return ai.norm_punct(tr) if zh_out else tr


# ---------- 对话 ----------


def _drop_old_images(messages: list[dict], keep: int) -> None:
    """把较早批次的原图换成占位文本:历史里每批图片都要重发,不换掉会爆 token。

    保留最近 keep 批的图(紧邻上下文),更早的批只留文字。
    """
    if keep < 0:
        return
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    for i in users[: max(0, len(users) - keep)]:
        content = messages[i]["content"]
        if not isinstance(content, list):
            continue
        texts = [c.get("text", "") for c in content if c.get("type") == "text"]
        messages[i]["content"] = [
            {
                "type": "text",
                "text": (texts[0] if texts else "") + "\n(这一批的图片已省略,顺序不变)",
            }
        ]


class _Reader:
    """一个对话:按顺序把帧分批发出去,解析结果按帧序返回。"""

    def __init__(self, cfg: dict, system: str, *, quiet: bool, chat):
        self.cfg = cfg
        self.system = system
        self.quiet = quiet
        self.chat = chat
        self.messages: list[dict] = [{"role": "system", "content": system}]

    def _ask(self, content: list[dict]) -> str:
        self.messages.append({"role": "user", "content": content})
        # temperature=0:这一路是「照抄画面」,要的是稳定复现,不是文采
        reply = self.chat(
            self.messages,
            self.cfg,
            quiet=self.quiet,
            timeout=settings.VISION_TIMEOUT,
            temperature=0.0,
        )
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def _read_chunk(
        self, chunk: list[Path], first: int, total: int
    ) -> dict[int, list[tuple[str, str]]]:
        """读一小批:块数对不上就对半拆开重读,单帧才原地带图重问一次(错位比缺帧严重)。

        返回 {chunk 下标: [(原文, 译文), ...]};空列表=这一帧确认没有字幕。
        失败的往返整段从对话里删掉(回到 mark):错答留在历史里既涨 token 又给后续
        批次示范错格式。重问/拆读必须重发图:只发文字时模型看不见图,只能复读错答。
        多帧批次不做整批原地重问:temperature=0 下同一批图多半还是同样错,白花一次
        整批输出(日志实测 20 帧重问 4272+5456 completion 仍对不上);直接拆半只多
        花一次系统提示词前缀,比整批重试便宜得多。
        """
        frames = [load_frame(p) for p in chunk]
        images: list[dict] = [
            {"type": "image_url", "image_url": {"url": f.data_url()}} for f in frames
        ]
        content: list[dict] = [
            {"type": "text", "text": _batch_note(len(frames), first, total)}
        ] + images
        mark = len(self.messages)
        parsed = parse_blocks(self._ask(content), len(frames))
        if parsed is None:
            del self.messages[mark:]
            if len(frames) == 1:  # 单帧重问只多一张图,便宜,再给一次机会
                fix = (
                    "你上面的块数与图片张数不一致。这批是 1 张图,"
                    "请重新输出恰好 1 个块(块内按句一组 S:/T:,没有字幕就一行 0),"
                    "顺序与图片一致,不要解释。"
                )
                parsed = parse_blocks(
                    self._ask([{"type": "text", "text": fix}] + images), 1
                )
                if parsed is None:
                    del self.messages[mark:]
        if parsed is None:
            if len(chunk) == 1:
                if not self.quiet:
                    print(f"  视觉整读:第 {first} 帧块数对不上,跳过(留给后续兜底)")
                return {}
            mid = len(chunk) // 2
            if not self.quiet:
                print(
                    f"  视觉整读:第 {first}–{first + len(chunk) - 1} 帧块数对不上,拆半重读"
                )
            left = self._read_chunk(chunk[:mid], first, total)
            right = self._read_chunk(chunk[mid:], first + mid, total)
            return {**left, **{k + mid: v for k, v in right.items()}}
        # 成功才把较早批次的原图换成占位文本:失败路径要在重问/拆半时重发图,
        # 提前占位会把上一批的图也抹掉
        _drop_old_images(self.messages, max(1, settings.VISION_HISTORY_IMAGES))
        return {j: pairs for j, pairs in enumerate(parsed)}


def read_translate(
    paths: list[Path],
    cfg: dict,
    *,
    comment: str | None = None,
    glossary: dict[str, str] | None = None,
    prompt_file: str | None = None,
    src_lang: str | None = None,
    to_lang: str | None = None,
    tags: str | None = None,
    quiet: bool = False,
    on_batch=None,
    chat=None,
) -> dict[int, list[tuple[str, str]]]:
    """读完全部关键帧,返回 {帧下标(0 基,对应 paths): [(原文, 译文), ...]}。

    默认整篇一个对话(顺序读、上下文连贯);VISION_CONCURRENCY>1 时把帧按顺序切成
    N 段,各自一个对话并行,只提速、不改顺序。on_batch(mapping) 每读完一批回调一次
    (键是 paths 的下标),供上层增量落盘缓存。一帧一屏多句时列表有多项;
    空列表表示这一帧没有字幕(已读过,重跑不用再读)。
    """
    if not paths:
        return {}
    chat = chat or ai.chat
    system = system_prompt(
        comment=comment,
        glossary=glossary,
        prompt_file=prompt_file,
        src_lang=src_lang,
        to_lang=to_lang,
        tags=tags,
    )
    zh_out = "中" in (to_lang or settings.TARGET_LANG)
    n_conv = max(1, min(settings.VISION_CONCURRENCY, len(paths)))
    size = (len(paths) + n_conv - 1) // n_conv  # 连续切段:第 i 段是第 i*size 帧起
    out: dict[int, list[tuple[str, str]]] = {}
    lock = threading.Lock()

    def run(idx: int, part: list[Path]) -> None:
        first = idx * size
        reader = _Reader(cfg, system, quiet=quiet, chat=chat)
        # 每读完一批就回调,而不是整段读完:中断时已读的不丢
        per = max(1, settings.VISION_FRAMES_PER_REQUEST)
        for s in range(0, len(part), per):
            # 说明里的帧号从 1 数(给人看),回填下标仍从 0 数
            got = reader._read_chunk(part[s : s + per], first + s + 1, len(paths))
            batch = {
                s + j: [(src, _clean_tr(tr, zh_out)) for src, tr in pairs]
                for j, pairs in got.items()
            }
            with lock:
                out.update({first + k: v for k, v in batch.items()})
                if on_batch:
                    on_batch({first + k: v for k, v in batch.items()})
            if not quiet:
                print(
                    f"  视觉整读 对话{idx + 1}/{n_conv}:"
                    f"第 {first + s + 1}–{first + s + len(part[s : s + per])} 帧,"
                    f"{len(batch)} 帧有字幕"
                )

    if n_conv == 1:
        run(0, paths)
    else:
        threads = [
            threading.Thread(
                target=run, args=(i, paths[i * size : (i + 1) * size]), daemon=True
            )
            for i in range(n_conv)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    return out


# ---------- 缓存(帧名 -> [原文, 译文]) ----------

# 「读过且确认无字幕」的哨兵:与「还没读」区分开,否则无字帧每轮都要重读重问
_NONE = "\x00"


def cache_meta(cfg: dict | None, geom: dict | None = None) -> dict:
    """缓存元数据:换模型/换抽帧几何都会让旧结果失效。

    与 OCR 缓存同理:帧名只是抽帧序号,不含裁剪区与帧率,几何变了同一帧名
    指向完全不同的画面,沿用旧文本会让整片字幕错位。
    """
    meta = {"v": 2, "model": (cfg or {}).get("model") or ""}
    if geom:
        meta["geom"] = geom
    return meta


def load_cache(
    path: Path | None, force: bool, meta: dict
) -> dict[str, list[list[str]]]:
    """读视觉整读缓存;--force 或元数据不符时返回空(整批重读)。

    值是该帧的句对列表 [[原文, 译文], ...],空列表=该帧确认没有字幕(同样是「已读」,
    重跑时不再送模型)。旧版缓存每帧只有一条 [原文, 译文],读入时当作该帧一句。
    """
    if not path or force or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError, OSError:
        return {}
    if not isinstance(data, dict):
        return {}
    got = data.pop("__meta__", None)
    want = {k: v for k, v in meta.items() if k != "v"}
    have = (
        {k: v for k, v in (got or {}).items() if k != "v"}
        if isinstance(got, dict)
        else None
    )
    if have != want:
        return {}
    out: dict[str, list[list[str]]] = {}
    for k, v in data.items():
        if not isinstance(v, list):
            continue
        if isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v):
            v = [v]  # 旧格式:整帧一条
        if all(
            isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)
            for x in v
        ):
            out[k] = [["" if y == _NONE else y for y in x] for x in v]
    return out


def save_cache(
    path: Path | None, cache: dict[str, list[list[str]]], meta: dict
) -> None:
    """落盘(原子写由 utils 负责);空 cache 也写,好让旧元数据彻底失效。"""
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        k: [[x if x else _NONE for x in pair] for pair in v]
        for k, v in cache.items()
        if isinstance(v, list)
    }
    utils.atomic_write_text(
        path, json.dumps({**body, "__meta__": meta}, ensure_ascii=False)
    )
