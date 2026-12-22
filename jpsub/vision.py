"""视觉整读工作流:关键帧逐帧送视觉模型,在一个对话里按顺序读图并直接产出原文+译文。

与「百度 OCR → 文本翻译」并列的另一条链路:算法选完关键帧后不送 OCR,而是把关键帧
按顺序一帧一张图发给视觉模型,由模型一次给出日文原文与中文译文。

为什么这么做(与 OCR 路线相比的取舍):
- 识别准确率:模型能靠上下文与剧情推断糊掉的小字,不必逐帧硬认;
- 一致性:整篇在同一对话里,人物称呼、术语、语气不会前后漂;
- 代价:视觉 token 比文本贵一个量级(实测 ≈ 像素/1000,640x360 帧约 230 token/帧),
  只适合「准确率优先」的素材,见 docs/learn/07-视觉整读.md。

为什么一帧一张图、不拼图(2026-11 实测本机端点):
- 视觉按图像 token 计费,不按张数/次数:0.077MP 小图 ≈ 87 token/张,2.6MP ≈ 2668 token;
- 5 帧拼一张 640x800 花 597 token,同样 5 帧分 5 张只要 500 token —— 拼图的编号带与
  分隔带纯属白花 token,且拼得越多每帧有效像素越低,小字越糊;
- 一次请求发一批(长文 4 张 VISION_BATCH_IMAGES,非长文 20 张 VISION_BATCH_IMAGES_SHORT):
  一屏多句时输出长、批要小,一屏一句时图多、批可以大。多图共用一轮历史,system 与已读
  历史只发一次;整批校验格式,不合格先不带图重排一次,仍不合格就把这轮往返删掉、
  这一批退回逐帧单发(每帧自己再校验重试),过完这批下一个批照旧整批发。
故:每帧原图直送,同一对话里按顺序读,需要速度时可开 VISION_CONCURRENCY 个对话,
各自负责连续的一段。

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
import hashlib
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


def _frame_note(first: int, total: int) -> str:
    """这一张图的说明:只讲清帧号,输出格式照提示词里的读图契约。"""
    return f"这是第 {first}/{total} 帧(只 1 张图),按上面的读图模式输出这一帧。"


def _batch_note(firsts: list[int], total: int) -> str:
    """这一批图的说明:讲清覆盖哪几帧、共几张图(图序即块序)。"""
    if len(firsts) == 1:
        return _frame_note(firsts[0], total)
    return (
        f"这是第 {firsts[0]}~{firsts[-1]}/{total} 帧,共 {len(firsts)} 张图"
        f"(图序即块序,每张图一个块),按上面的读图模式输出这 {len(firsts)} 帧。"
    )


# ---------- 回复解析 ----------


def _strip_field_prefix(line: str) -> str:
    """去掉字段行前的帧号前缀(只在不剥就认不出 S:/T: 时做)。"""
    m = _INDEX_PREFIX.match(line)
    if not m:
        return line
    rest = line[m.end() :]
    return rest if _SRC_FIELD.match(rest) or _TR_FIELD.match(rest) else line


def _parse_reply_blocks(reply: str) -> list[tuple[list[str], list[str], bool]]:
    """把回复按空行切成原始块:(S 行列表, T 行列表, 是否出现无字幕标记)。"""
    blocks: list[tuple[list[str], list[str], bool]] = []
    srcs: list[str] = []
    trs: list[str] = []
    last = ""  # 最近一行是 S 还是 T(无前缀续行接到它后面)
    in_block = False
    has_marker = False  # 块内出现过 S:/T:/0 才算一帧;只有解释文字不算块
    empty_seen = False

    def flush() -> None:
        nonlocal srcs, trs, last, in_block, has_marker, empty_seen
        if in_block and has_marker:
            blocks.append((srcs, trs, empty_seen))
        srcs, trs, last, in_block, has_marker, empty_seen = (
            [],
            [],
            "",
            False,
            False,
            False,
        )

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
            empty_seen = True
            continue  # 「空」块:块内不收集句,flush 时自然是空列表
        if _INDEX_LINE.match(line):  # 单行帧号/序号:当块边界丢掉
            flush()
            continue
        line = _strip_field_prefix(line)
        in_block = True
        m = _SRC_FIELD.match(line)
        if m:
            has_marker = True
            srcs.append(m.group(1).strip())
            last = "s"
            continue
        m = _TR_FIELD.match(line)
        if m:
            has_marker = True
            trs.append(m.group(1).strip())
            last = "t"
            continue
        # 无前缀续行:接在最近一条 S 或 T 后面
        if last == "t" and trs:
            trs[-1] += line
        elif last == "s" and srcs:
            srcs[-1] += line
    flush()
    return blocks


def parse_blocks(reply: str, count: int) -> list[list[tuple[str, str]]] | None:
    """把回复解析成与图片一一对应的列表:每张图一个句对列表(空列表=这一帧没有字幕)。

    一帧一块、块间空行;块内按句可以有多组「S:/T:」(画面一屏多句时由模型拆开)。
    块内 S 行与 T 行分别按出现顺序配对:既能认逐句交替(S,T,S,T),也能认模型
    实际常写的整块先列完 S 再列完 T(S,S,T,T)——按 cur 覆盖会让前几句译文丢光。
    顺序即帧序:模型不需要写帧号,靠「每张图一个块」对齐。块数不等于 count 时返回
    None(调用方重问或拆半重试),绝不按位置硬贴 —— 少一块会让后面所有帧错位,
    比缺这几帧严重得多。
    """
    raw = _parse_reply_blocks(reply)
    blocks: list[list[list[str]]] = []
    for srcs, trs, _empty in raw:
        pairs: list[list[str]] = []
        for i in range(max(len(srcs), len(trs))):
            src = srcs[i] if i < len(srcs) else ""
            tr = trs[i] if i < len(trs) else ""
            if src.strip() or tr.strip():
                pairs.append([src, tr])
        blocks.append(pairs)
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


def _check_block(srcs: list[str], trs: list[str], empty_seen: bool) -> str:
    """校验一块(一张图)的 S/T 行,返回失败原因;空串=通过。"""
    has_text = any(s.strip() for s in srcs) or any(t.strip() for t in trs)
    if empty_seen and has_text:
        return "同一块里同时写了无字幕标记和字幕行"
    if not has_text:
        return ""
    if not any(s.strip() for s in srcs):
        return "块里没有原文行"
    if not any(t.strip() for t in trs):
        return f"块里有 {len(srcs)} 句原文,但没有译文行"
    if len(srcs) != len(trs):
        return f"块里原文 {len(srcs)} 句、译文 {len(trs)} 句,数量不相等,必须逐句按顺序一一对应"
    for i, (src, tr) in enumerate(zip(srcs, trs), 1):
        if not src.strip():
            return f"第 {i} 句原文为空"
        if not tr.strip():
            return f"第 {i} 句译文为空"
    return ""


def _check_batch(
    reply: str, count: int
) -> tuple[list[list[tuple[str, str]]] | None, str]:
    """校验 count 张图(一批)的回答:返回 (每张图一份句对列表, 失败原因)。"""
    raw = _parse_reply_blocks(reply)
    if not raw:
        return None, "输出里没有可识别的字幕块"
    if len(raw) != count:
        what = f"这一批有 {count} 张图" if count > 1 else "这一批只有 1 张图"
        return None, (
            f"输出了 {len(raw)} 个块,但{what};每张图只能输出一个块,块内不要空行"
        )
    for i, (srcs, trs, empty_seen) in enumerate(raw, 1):
        err = _check_block(srcs, trs, empty_seen)
        if err:
            return None, (f"第 {i} 张图:{err}" if count > 1 else err)
    parsed = parse_blocks(reply, count)
    if parsed is None:
        return None, "输出块格式不对"
    return parsed, ""


def _check_single(reply: str) -> tuple[list[tuple[str, str]] | None, str]:
    """校验单图回答:返回 (句对列表, 失败原因)。空列表=这一帧没有字幕。"""
    parsed, err = _check_batch(reply, 1)
    return (parsed[0] if parsed is not None else None), err


def _clean_tr(tr: str, zh_out: bool) -> str:
    """译文清理:去掉模型残留的术语标记,中文目标语统一标点。"""
    tr = tr.replace("⟦", "").replace("⟧", "").strip()
    return ai.norm_punct(tr) if zh_out else tr


# ---------- 对话 ----------


def _drop_old_images(messages: list[dict], keep: int) -> None:
    """把较早批次的原图换成占位文本:历史里每批图片都要重发,不换掉会爆 token。

    保留最近 keep 批的图(紧邻上下文),更早的批只留文字。
    已是占位文本的消息直接跳过:重复追加占位句会让每轮的历史前缀都不一样,
    提示词缓存从被改写处起全部失效(实测只剩固定 system 段 1536 token 命中)。
    """
    if keep < 0:
        return
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    for i in users[: max(0, len(users) - keep)]:
        content = messages[i]["content"]
        if not isinstance(content, list) or not any(
            c.get("type") == "image_url" for c in content
        ):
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

    def _ask(self, content: list[dict], *, n_images: int = 1) -> str:
        self.messages.append({"role": "user", "content": content})
        # temperature=0:这一路是「照抄画面」,要的是稳定复现,不是文采
        # 输出上限按本批图数放大:多图一批要输出 N 个块
        # 封顶 VISION_OUTPUT_TOKENS_MAX:20 张一批时 20×MAX_OUTPUT_TOKENS 会超端点上限
        reply = self.chat(
            self.messages,
            self.cfg,
            quiet=self.quiet,
            timeout=settings.VISION_TIMEOUT,
            temperature=0.0,
            max_tokens=min(
                settings.MAX_OUTPUT_TOKENS * n_images, settings.VISION_OUTPUT_TOKENS_MAX
            )
            if settings.MAX_OUTPUT_TOKENS
            else 0,
        )
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def _read_frame(
        self, path: Path, first: int, total: int
    ) -> list[tuple[str, str]] | None:
        """读一张图并立即校验格式;不合格不发图重问,只让模型按错误原因重排上一次输出。

        返回 [(原文, 译文), ...];空列表=这一帧确认没有字幕,None=重试仍不合格(跳过)。
        重试不带图:上一次回答已在对话里,只补一条文本指出不合格原因与重排要求,省一张图
        与整批前缀。重试成功后把错答和纠正提示从历史里删掉,只留「本帧图 + 最终回答」;
        两次都不合格则整段往返删掉,不给后续帧示范错格式。
        """
        frame = load_frame(path)
        content: list[dict] = [
            {"type": "text", "text": _frame_note(first, total)},
            {"type": "image_url", "image_url": {"url": frame.data_url()}},
        ]
        mark = len(self.messages)
        pairs, err = _check_single(self._ask(content))
        if pairs is None:
            fix = (
                f"你上面的输出不合格:{err}。不要再看图,按上面的读图契约把这一帧重新输出一遍:"
                "只输出这一帧的字幕内容,不要解释。"
            )
            pairs, err = _check_single(self._ask([{"type": "text", "text": fix}]))
            if pairs is None:
                del self.messages[mark:]
                if not self.quiet:
                    print(
                        f"  视觉整读:第 {first} 帧重试仍不合格({err}),跳过(留给后续兜底)"
                    )
                return None
            self.messages[mark:] = [self.messages[mark], self.messages[-1]]
        # 成功才把较早帧的原图换成占位文本:重试要靠上一条带图消息
        _drop_old_images(self.messages, max(1, settings.VISION_HISTORY_IMAGES))
        return pairs

    def _read_batch(
        self, frames: list[tuple[Path, int]], total: int
    ) -> list[list[tuple[str, str]] | None]:
        """一批图(≤ 当前批大小张)一次请求;整批不合格退回逐帧单发。

        返回与 frames 等长的列表:每项该帧的句对列表,None=该帧重试仍不合格(跳过)。
        逐帧单发只适用于这一批,过完这批下一个批仍整批发。
        """
        n = len(frames)
        if n == 1:
            return [self._read_frame(frames[0][0], frames[0][1], total)]
        content: list[dict] = [
            {"type": "text", "text": _batch_note([f for _, f in frames], total)}
        ]
        for path, _first in frames:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": load_frame(path).data_url()},
                }
            )
        mark = len(self.messages)
        pairs, err = _check_batch(self._ask(content, n_images=n), n)
        retried = False
        if pairs is None:
            fix = (
                f"你上面的输出不合格:{err}。不要再看图,按上面的读图契约把这 {n} 张图重新输出一遍:"
                f"只输出这 {n} 帧的字幕内容,不要解释。"
            )
            pairs, err = _check_batch(
                self._ask([{"type": "text", "text": fix}], n_images=n), n
            )
            retried = True
        if pairs is not None:
            if retried:  # 重排成功:错答与纠正提示不留历史(否则白花 token、示范错格式)
                self.messages[mark:] = [self.messages[mark], self.messages[-1]]
            # 成功才把较早批次的图换成占位:重试要靠上一条带图消息
            _drop_old_images(self.messages, max(1, settings.VISION_HISTORY_IMAGES))
            return list(pairs)
        # 整批两轮都不合格:把本批往返从历史里删掉,退回逐帧单发(每帧各自带重试)
        del self.messages[mark:]
        if not self.quiet:
            print(
                f"  视觉整读:第 {frames[0][1]}~{frames[-1][1]} 帧整批不合格({err}),改逐帧单发"
            )
        return [self._read_frame(path, first, total) for path, first in frames]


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
    long: bool = False,
    quiet: bool = False,
    on_batch=None,
    chat=None,
) -> dict[int, list[tuple[str, str]]]:
    """读完全部关键帧,返回 {帧下标(0 基,对应 paths): [(原文, 译文), ...]}。

    默认整篇一个对话(顺序读、上下文连贯);VISION_CONCURRENCY>1 时把帧按顺序切成
    N 段,各自一个对话并行,只提速、不改顺序。on_batch(mapping) 每读完一批回调一次
    (键是 paths 的下标),供上层增量落盘缓存。一帧一屏多句时列表有多项;
    空列表表示这一帧没有字幕(已读过,重跑不用再读)。

    long 决定每批图数:长文模式(一屏多句、输出长)用 VISION_BATCH_IMAGES,
    非长文模式(一屏一句、输出短)用 VISION_BATCH_IMAGES_SHORT。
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
        step = max(
            1,
            settings.VISION_BATCH_IMAGES
            if long
            else settings.VISION_BATCH_IMAGES_SHORT,
        )
        # 每读完一批就回调,而不是整段读完:中断时已读的不丢
        for s in range(0, len(part), step):
            chunk = part[s : s + step]
            # 说明里的帧号从 1 数(给人看),回填下标仍从 0 数
            frames = [(p, first + s + k + 1) for k, p in enumerate(chunk)]
            results = reader._read_batch(frames, len(paths))
            batch: dict[int, list[tuple[str, str]]] = {}
            for k, pairs in enumerate(results):
                if pairs is not None:
                    batch[s + k] = [(src, _clean_tr(tr, zh_out)) for src, tr in pairs]
            with lock:
                out.update({first + k: v for k, v in batch.items()})
                if on_batch:
                    on_batch({first + k: v for k, v in batch.items()})
            if not quiet:
                print(
                    f"  视觉整读 对话{idx + 1}/{n_conv}:"
                    f"第 {first + s + 1}~{first + s + len(chunk)} 帧,"
                    f"{len(batch)}/{len(chunk)} 帧有字幕"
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


def context_key(
    *,
    comment: str | None = None,
    glossary: dict[str, str] | None = None,
    prompt_file: str | None = None,
    src_lang: str | None = None,
    to_lang: str | None = None,
    tags: str | None = None,
    long: bool = False,
) -> str:
    """读图上下文指纹:实际系统提示词(翻译规则 + 读图契约 + 背景 + 术语)与长文模式。

    这些都会改变模型输出(拆句数量、译名、语气、批大小),必须进缓存元数据,
    否则改了提示词/术语表仍复用旧结果。提示词文件缺失时用路径名占位,真正的
    报错留给 read_translate(缓存全命中时不必读文件)。
    """
    try:
        sys_text = system_prompt(
            comment=comment,
            glossary=glossary,
            prompt_file=prompt_file,
            src_lang=src_lang,
            to_lang=to_lang,
            tags=tags,
        )
    except OSError:
        sys_text = f"missing:{prompt_file or settings.VISION_PROMPT_FILE}"
    blob = json.dumps([sys_text, bool(long)], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def cache_meta(cfg: dict | None, ctx: str = "") -> dict:
    """缓存元数据:模型、单图编码参数与读图上下文任一变化,旧结果整批作废。

    帧键是帧内容指纹(frames.frame_key):换视频/改 crop 后同序号帧内容不同,键
    自然不同,不必再把抽帧几何写进 meta。这里只放**无法内容寻址**的参数。"""
    return {
        "v": 3,
        "model": (cfg or {}).get("model") or "",
        "image": {
            "max_side": settings.VISION_MAX_SIDE,
            "max_bytes": settings.VISION_MAX_BYTES,
            "quality": settings.VISION_QUALITY,
        },
        "ctx": ctx,
    }


def load_cache(
    path: Path | None, force: bool, meta: dict
) -> dict[str, list[list[str]]]:
    """读视觉整读缓存(键是帧内容指纹);--force 或元数据不符时返回空(整批重读)。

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
