"""验收:视觉整读工作流(vision.py + pipeline.vision_segments)。

钉住六件事:
- 一帧一张图:未超上限的 JPEG 原字节直送(不重编码),超限才缩放;
- 回复解析按顺序对齐:每张图一个块,「空」= 无字幕帧,块数不符返回 None(不硬贴);
- 块数不符时多帧批次直接对半拆开重读,单帧才带图重问一次,仍失败才放弃;
- 失败的往返不留对话历史(不错答示范、不涨 token);
- 分批仍在同一对话里(系统提示词只发一次),历史批次的原图换成占位文本;
- VISION_CONCURRENCY>1 时按顺序切段、各自一个对话并行,结果仍按帧序;
- 逐帧译文能贴回合并后的段;缓存按模型/读图上下文失效,键是帧内容指纹,无字帧记「已读」。

运行:``.venv/bin/python tests/verify_vision.py``;全部通过时退出码 0。
"""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw

from jpsub import frames, pipeline, settings, vision

_passed = 0
_failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"[ok  ] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}{(' ' + detail) if detail else ''}")


def make_frames(dir_: Path, n: int, w: int = 640, h: int = 120) -> list[Path]:
    """造 n 张「字幕条」帧:黑底白字,尺寸与真实裁剪帧一致。"""
    out = []
    for i in range(n):
        im = Image.new("RGB", (w, h), (10, 10, 10))
        ImageDraw.Draw(im).text(
            (8, h // 3), f"frame {i + 1} text", fill=(240, 240, 240)
        )
        p = dir_ / f"frame_{i + 1:06d}.jpg"
        im.save(p, "JPEG", quality=92)
        out.append(p)
    return out


def _img_count(messages: list[dict]) -> int:
    """最近一条消息里带了几张图(历史里的图不算本次发送)。"""
    last = messages[-1]["content"]
    return sum(
        1
        for c in (last if isinstance(last, list) else [])
        if c.get("type") == "image_url"
    )


def _texts(messages: list[dict]) -> list[str]:
    return [
        "".join(c.get("text", "") for c in m["content"] if c.get("type") == "text")
        for m in messages
        if m["role"] == "user" and isinstance(m["content"], list)
    ]


def test_load_frame(tmp: Path) -> None:
    small = make_frames(tmp, 1, 320, 120)
    f = vision.load_frame(small[0])
    check(
        "未超上限的帧原字节直送(不重编码)",
        not f.resized and f.data == small[0].read_bytes(),
    )
    check(
        "帧尺寸取自图片头", (f.width, f.height) == (320, 120), f"{f.width}x{f.height}"
    )
    big = make_frames(tmp, 1, 800, 400)
    f2 = vision.load_frame(big[0], max_side=200, max_bytes=10_000_000)
    check(
        "超长边才缩放",
        f2.resized and max(f2.width, f2.height) == 200,
        f"{f2.width}x{f2.height}",
    )
    f3 = vision.load_frame(big[0], max_side=4096, max_bytes=2000)
    check("超字节才重编码", f3.resized and len(f3.data) <= 4000, f"{len(f3.data)}B")
    check(
        "data_url 是 data:image/jpeg;base64",
        f.data_url().startswith("data:image/jpeg;base64,"),
    )


def test_parse_blocks() -> None:
    reply = "原: あ\n译: 啊\n\n原: い\n译: 咦\n\n原: う\n译: 呜"
    got = vision.parse_blocks(reply, 3)
    check(
        "按顺序解析三块",
        got == [[("あ", "啊")], [("い", "咦")], [("う", "呜")]],
        str(got),
    )

    with_empty = "原: あ\n译: 啊\n\n空\n\n原: う\n译: 呜"
    got = vision.parse_blocks(with_empty, 3)
    check(
        "「空」块=无字幕帧(空列表)",
        got == [[("あ", "啊")], [], [("う", "呜")]],
        str(got),
    )

    check("块数与图片数不符返回 None", vision.parse_blocks("原: あ\n译: 啊", 2) is None)
    check(
        "多给一块也算不符",
        vision.parse_blocks("原: あ\n译: 啊\n\n原: い\n译: 咦", 1) is None,
    )

    got = vision.parse_blocks("原：あ\n译文：啊", 1)
    check("全角冒号/中文栏名都能认", got == [[("あ", "啊")]], str(got))
    got = vision.parse_blocks("译: 啊\n原: あ", 1)
    check("译文先出也能归位", got == [[("あ", "啊")]], str(got))
    got = vision.parse_blocks("```\n原: あ\n译: 啊\n```", 1)
    check("代码块围栏被剥掉", got == [[("あ", "啊")]], str(got))
    got = vision.parse_blocks("第 1 帧\n原: あ\n译: 啊\n\n#2\n原: い\n译: 咦", 2)
    check(
        "模型自带的帧号行被丢掉",
        got == [[("あ", "啊")], [("い", "咦")]],
        str(got),
    )
    got = vision.parse_blocks("原: あ\n译: 啊\n（这句是承接上一句的）", 1)
    check(
        "无前缀续行接在译文后",
        got == [[("あ", "啊（这句是承接上一句的）")]],
        str(got),
    )
    got = vision.parse_blocks("空\n\n空", 2)
    check("整批都是无字幕帧", got == [[], []], str(got))
    dup = "原: あ\n译: 啊\n\n原: あ\n译: 空\n\n原: い\n译: 咦"
    got = vision.parse_blocks(dup, 3)
    check(
        "同字幕的下一帧写「译: 空」按同上处理",
        got == [[("あ", "啊")], [("あ", "啊")], [("い", "咦")]],
        str(got),
    )
    got = vision.parse_blocks("原: あ\n译: 啊\n\n原: あ", 2)
    check(
        "同字幕但漏了译文也照抄上一块",
        got == [[("あ", "啊")], [("あ", "啊")]],
        str(got),
    )
    # 省 token 标记:单字母 S/T、无字幕 0
    got = vision.parse_blocks("S:あ\nT:啊\n\n0\n\nS:い\nT:咦", 3)
    check(
        "S:/T:/0 短标记能认",
        got == [[("あ", "啊")], [], [("い", "咦")]],
        str(got),
    )
    # 一屏多句:一块内多组 S/T
    got = vision.parse_blocks("S:あ\nT:啊\nS:い\nT:咦\n\n0", 2)
    check(
        "一块内多句(模型拆句)",
        got == [[("あ", "啊"), ("い", "咦")], []],
        str(got),
    )
    got = vision.parse_blocks("S:あ\nS:い\nS:う\nT:啊\nT:咦\nT:呜", 1)
    check(
        "整块先列完 S 再列 T 也能逐句配对",
        got == [[("あ", "啊"), ("い", "咦"), ("う", "呜")]],
        str(got),
    )
    got = vision.parse_blocks("1. S:あ\nT:啊\n---\n2. S:い\nT:咦", 2)
    check(
        "字段行编号前缀与分隔线能认",
        got == [[("あ", "啊")], [("い", "咦")]],
        str(got),
    )
    got = vision.parse_blocks("S:あ\nT:啊\n2\nS:い\nT:咦", 2)
    check(
        "块间单行帧号当块边界",
        got == [[("あ", "啊")], [("い", "咦")]],
        str(got),
    )


def test_workflow_pick() -> None:
    """工作流默认值:整屏(crop 1,拓也类)走视觉,其余走 OCR;预设/显式可覆盖。"""
    old = (settings.WORKFLOW, settings.CROP_WORKFLOW, dict(settings.CROP_PRESETS))
    try:
        settings.WORKFLOW, settings.CROP_WORKFLOW = "auto", {}
        settings.CROP_PRESETS = {"1": "0.03:0.03:0.02:0.02"}
        check(
            "crop 1 判为整屏",
            settings.is_full_crop("1") and settings.is_full_crop("0:0:0:0"),
        )
        check("近整屏(拓也预设)算整屏", settings.is_full_crop("0.03:0.02:0.02:0.02"))
        check("裁字幕条不算整屏", not settings.is_full_crop("0.78:0.02:0.01:0.01"))
        check("自动:整屏走视觉", settings.pick_workflow("1") == "vision")
        check("自动:裁条走 OCR", settings.pick_workflow("0.78:0.02:0.01:0.01") == "ocr")
        settings.CROP_WORKFLOW = {"1": "ocr"}
        check(
            "预设键覆盖自动判定", settings.pick_workflow("0.03:0.03:0.02:0.02") == "ocr"
        )
        check(
            "拓也预设值命中预设键",
            settings.pick_workflow("0.03:0.03:0.02:0.02") == "ocr",
        )
        check("预设键不误伤其它 crop", settings.pick_workflow("1") == "ocr")
        settings.CROP_WORKFLOW = {"0.78:0.02:0.01:0.01": "vision"}
        check(
            "直接写 crop 值也能指定",
            settings.pick_workflow("0.78:0.02:0.01:0.01") == "vision",
        )
        settings.WORKFLOW = "ocr"
        check("WORKFLOW 覆盖自动判定", settings.pick_workflow("1") == "ocr")
        check("显式指定优先于一切", settings.pick_workflow("1", "vision") == "vision")
        check(
            "显式 OCR 也能压回",
            settings.pick_workflow("0.78:0.02:0.01:0.01", "ocr") == "ocr",
        )
        settings.WORKFLOW = "vision"
        check(
            "WORKFLOW=vision 时裁条也走视觉",
            settings.pick_workflow("0.78:0.02:0.01:0.01") == "vision",
        )
    finally:
        settings.WORKFLOW, settings.CROP_WORKFLOW = old[0], old[1]
        settings.CROP_PRESETS = old[2]


def test_system_prompt() -> None:
    p = vision.system_prompt(
        comment="拓也的日常", glossary={"ホモ": "木毛"}, tags="AI拓也"
    )
    check(
        "含翻译硬规则(不调序)",
        "原句先出现的成分" in p and "译文里也先出现" in p,
    )
    check("含读图契约(每张图一个块)", "块" in p and "0" in p, p[-200:])
    check(
        "读图契约要求块内逐句拆(S:/T:/0 标记)",
        "S:" in p and "T:" in p and "逐句拆开" in p,
        p[-200:],
    )
    check(
        "背景/术语/标签都插进去了",
        "拓也的日常" in p and "ホモ = 木毛" in p and "AI拓也" in p,
    )
    check("没有残留占位符 {src}/{tgt}", "{src}" not in p and "{tgt}" not in p)
    got = vision._vision_prompt_path("prompts/不存在.txt")
    check(
        "提示词路径按程序根解析",
        got == settings.program_root() / "prompts" / "不存在.txt",
        str(got),
    )
    old_prompt = settings.VISION_PROMPT_FILE
    try:
        settings.VISION_PROMPT_FILE = "prompts/不存在的提示词.txt"
        try:
            vision._vision_prompt_text("日语", "中文")
            check("提示词缺失直接报错", False, "未报错")
        except FileNotFoundError as e:
            msg = str(e)
            check(
                "提示词缺失直接报错",
                "读图提示词" in msg and "程序根" in msg,
                msg,
            )
    finally:
        settings.VISION_PROMPT_FILE = old_prompt


def _fake_chat(frames_per_batch: list[int], replies: list[str]):
    """按调用顺序返回预设回复,同时记录每次请求带了几张图。"""
    calls: list[dict] = []

    def chat(messages, cfg, quiet=False, timeout=None, **kw):
        calls.append(
            {
                "images": _img_count(messages),
                "texts": _texts(messages),
                "max_tokens": kw.get("max_tokens"),
                "history": [
                    m["content"] if isinstance(m["content"], str) else str(m["content"])
                    for m in messages
                ],
            }
        )
        return replies[min(len(calls) - 1, len(replies) - 1)]

    return chat, calls


def test_read_translate_sequential(tmp: Path) -> None:
    paths = make_frames(tmp, 3)
    chat, calls = _fake_chat([1], ["原: あ\n译: 啊\n\n空\n\n原: う\n译: 呜"])
    got = vision.read_translate(paths, {}, quiet=True, chat=chat)
    check(
        "按顺序回填帧下标,无字帧记空列表",
        got == {0: [("あ", "啊")], 1: [], 2: [("う", "呜")]},
        str(got),
    )
    check(
        "非长文默认 20 张一批:3 帧一次请求带 3 张图",
        [c["images"] for c in calls] == [3],
        str([c["images"] for c in calls]),
    )
    check(
        "说明里讲了帧号区间与图数",
        (nums := [int(x) for x in re.findall(r"\d+", calls[0]["texts"][0])])
        and nums[0] == 1  # 首帧号
        and nums.count(3) >= 2  # 末帧号与总帧数/图数
        and 4 not in nums,
        calls[0]["texts"][0],
    )
    check(
        "max_tokens 按批量放大(图数 × MAX_OUTPUT_TOKENS)",
        calls[0]["max_tokens"] == settings.MAX_OUTPUT_TOKENS * 3,
        str(calls[0]["max_tokens"]),
    )


def test_batches_share_one_conversation(tmp: Path) -> None:
    paths = make_frames(tmp, 6)
    one = "原: あ\n译: 啊"
    chat, calls = _fake_chat([1], ["\n\n".join([one] * 4), "\n\n".join([one] * 2)])
    batches: list[dict] = []
    got = vision.read_translate(
        paths, {}, quiet=True, chat=chat, on_batch=batches.append, long=True
    )
    check("跨批仍是一个对话(6 帧 4+2 两次请求)", len(calls) == 2, str(len(calls)))
    check(
        "每读完一批就回调一份增量(逐帧句对列表)",
        len(batches) == 2
        and sorted(batches[0]) == [0, 1, 2, 3]
        and batches[1] == {4: [("あ", "啊")], 5: [("あ", "啊")]},
        str(batches),
    )
    check(
        "每批最多 4 张图",
        [c["images"] for c in calls] == [4, 2],
        str([c["images"] for c in calls]),
    )
    check("六帧都回填", sorted(got) == [0, 1, 2, 3, 4, 5], str(sorted(got)))
    check(
        "帧号接着往下数(第二批从第 5 帧起)",
        "第 5~6/6 帧" in calls[1]["texts"][-1],
        calls[1]["texts"][-1],
    )


def test_batch_size_by_long(tmp: Path) -> None:
    """每批图数按长文三态选:非长文 20 张(一屏一句、输出短),长文 4 张(一屏多句)。"""
    one = "原: あ\n译: 啊"
    paths = make_frames(tmp, 20)
    chat, calls = _fake_chat([1], ["\n\n".join([one] * 20)])
    got = vision.read_translate(paths, {}, quiet=True, chat=chat)
    check(
        "非长文 20 帧一次请求带 20 张图",
        [c["images"] for c in calls] == [20],
        str([c["images"] for c in calls]),
    )
    check("非长文 20 帧全回填", sorted(got) == list(range(20)), str(sorted(got)))
    check(
        "20 张一批的输出上限封顶 VISION_OUTPUT_TOKENS_MAX",
        calls[0]["max_tokens"] == settings.VISION_OUTPUT_TOKENS_MAX,
        str(calls[0]["max_tokens"]),
    )
    chat, calls = _fake_chat([1], ["\n\n".join([one] * 4)] * 5)
    got = vision.read_translate(paths, {}, quiet=True, chat=chat, long=True)
    check(
        "长文 20 帧按 4 张一批(5 次请求)",
        [c["images"] for c in calls] == [4] * 5,
        str([c["images"] for c in calls]),
    )
    check("长文 20 帧全回填", sorted(got) == list(range(20)), str(sorted(got)))
    old_s = settings.VISION_BATCH_IMAGES_SHORT
    settings.VISION_BATCH_IMAGES_SHORT = 3
    try:
        chat, calls = _fake_chat([1], ["\n\n".join([one] * 3)] * 2)
        vision.read_translate(paths[:6], {}, quiet=True, chat=chat)
    finally:
        settings.VISION_BATCH_IMAGES_SHORT = old_s
    check(
        "VISION_BATCH_IMAGES_SHORT 可调",
        [c["images"] for c in calls] == [3, 3],
        str([c["images"] for c in calls]),
    )


def test_split_retry(tmp: Path) -> None:
    paths = make_frames(tmp, 2)
    bad = "乱答一气"
    good = "原: あ\n译: 啊"
    chat, calls = _fake_chat([1], [bad, good, "原: い\n译: 咦"])
    old_b = settings.VISION_BATCH_IMAGES
    settings.VISION_BATCH_IMAGES = 1  # 逐帧路径:单帧重试
    try:
        got = vision.read_translate(paths, {}, quiet=True, chat=chat, long=True)
    finally:
        settings.VISION_BATCH_IMAGES = old_b
    check(
        "不合格重试成功,后续帧继续",
        got == {0: [("あ", "啊")], 1: [("い", "咦")]},
        str(got),
    )
    check(
        "重试不带图(1 张图后 0 张图)",
        [c["images"] for c in calls] == [1, 0, 1],
        str([c["images"] for c in calls]),
    )
    check(
        "重试提示带具体错误原因",
        any("不合格" in t and "没有可识别的字幕块" in t for t in calls[1]["texts"]),
        str(calls[1]["texts"]),
    )
    check(
        "重试成功后历史清掉错答与纠正提示",
        not any("乱答一气" in h or "不合格" in h for h in calls[2]["history"]),
        str(calls[2]["history"]),
    )


def test_single_frame_failure(tmp: Path) -> None:
    paths = make_frames(tmp, 1)
    two = "原: あ\n译: 啊\n\n原: い\n译: 咦"
    chat, calls = _fake_chat([1], [two, two])
    got = vision.read_translate(paths, {}, quiet=True, chat=chat)
    check("重试仍不合格则放弃这一帧(不硬贴)", got == {}, str(got))
    check(
        "不合格重试不带图",
        [c["images"] for c in calls] == [1, 0],
        str([c["images"] for c in calls]),
    )
    check(
        "提示说明多块与单图冲突",
        any("2 个块" in t and "只有 1 张图" in t for t in calls[1]["texts"]),
        str(calls[1]["texts"]),
    )

    chat, calls = _fake_chat([1], ["乱答一气", "S:あ\nT:啊"])
    got = vision.read_translate(paths, {}, quiet=True, chat=chat)
    check(
        "无图重试成功可用",
        got == {0: [("あ", "啊")]} and [c["images"] for c in calls] == [1, 0],
        str((got, [c["images"] for c in calls])),
    )


def test_concurrency(tmp: Path) -> None:
    paths = make_frames(tmp, 4)
    replies = ["原: あ\n译: 啊\n\n原: い\n译: 咦"] * 4
    chat, calls = _fake_chat([1], replies)
    old_c = settings.VISION_CONCURRENCY
    settings.VISION_CONCURRENCY = 2
    try:
        got = vision.read_translate(paths, {}, quiet=True, chat=chat)
    finally:
        settings.VISION_CONCURRENCY = old_c
    check(
        "两个对话各自只负责一段(每段 2 帧一批)",
        len(calls) == 2 and all(c["images"] == 2 for c in calls),
        str([c["images"] for c in calls]),
    )
    check("并发后仍按帧序回填", sorted(got) == [0, 1, 2, 3], str(sorted(got)))
    check(
        "每段从自己的帧号开始说明", any("3" in c["texts"][0] for c in calls), str(calls)
    )


def test_history_images_dropped(tmp: Path) -> None:
    paths = make_frames(tmp, 4)
    chat, calls = _fake_chat([1], ["原: あ\n译: 啊"] * 4)
    old_h = settings.VISION_HISTORY_IMAGES
    old_b = settings.VISION_BATCH_IMAGES
    settings.VISION_BATCH_IMAGES = 1  # 逐帧发才有跨轮历史可换占位
    settings.VISION_HISTORY_IMAGES = 1
    try:
        vision.read_translate(paths, {}, quiet=True, chat=chat, long=True)
    finally:
        settings.VISION_HISTORY_IMAGES = old_h
        settings.VISION_BATCH_IMAGES = old_b
    check(
        "历史批次的图片被换成占位文本",
        "(这一批的图片已省略" in calls[-1]["texts"][0],
        str(calls[-1]["texts"]),
    )
    n_ph = sum(t.count("(这一批的图片已省略") for t in calls[-1]["texts"])
    check(
        "占位句只追加一次(重复追加会让每轮历史前缀都变,提示词缓存全失效)",
        n_ph == 2,  # 4 帧里前 2 帧已换占位,第 3 帧留图做上下文
        f"占位句 {n_ph} 处:{calls[-1]['texts']}",
    )

    # VISION_HISTORY_IMAGES=0 也不能把刚发的这张图删掉:重试要靠它
    chat, calls = _fake_chat([1], ["原: あ\n译: 啊"] * 4)
    settings.VISION_BATCH_IMAGES = 1
    settings.VISION_HISTORY_IMAGES = 0
    try:
        vision.read_translate(paths, {}, quiet=True, chat=chat, long=True)
    finally:
        settings.VISION_HISTORY_IMAGES = old_h
        settings.VISION_BATCH_IMAGES = old_b
    last = calls[-1]
    check(
        "HISTORY_IMAGES=0 时最新一张原图仍在",
        last["images"] >= 1,
        str(last["images"]),
    )


def test_batch_retry_success(tmp: Path) -> None:
    """整批首次不合格、不带图重排成功:只留本批图+最终回答,错答与纠正提示不留历史。"""
    paths = make_frames(tmp, 8)
    one = "原: あ\n译: 啊"
    four = "\n\n".join([one] * 4)
    chat, calls = _fake_chat([1], ["乱答一气", four, four])
    old_b = settings.VISION_BATCH_IMAGES
    settings.VISION_BATCH_IMAGES = 4
    try:
        got = vision.read_translate(paths, {}, quiet=True, chat=chat, long=True)
    finally:
        settings.VISION_BATCH_IMAGES = old_b
    check(
        "批重排:首轮 4 图、重排 0 图、下一批仍 4 图",
        [c["images"] for c in calls] == [4, 0, 4],
        str([c["images"] for c in calls]),
    )
    check(
        "重排请求 max_tokens 也按图数放大",
        calls[1]["max_tokens"] == settings.MAX_OUTPUT_TOKENS * 4,
        str(calls[1]["max_tokens"]),
    )
    check("重排成功后 8 帧回填", sorted(got) == list(range(8)), str(sorted(got)))
    check(
        "重排成功后错答与纠正提示不留历史",
        not any("乱答一气" in h or "不合格" in h for h in calls[2]["history"]),
        str(calls[2]["history"]),
    )


def test_batch_fallback(tmp: Path) -> None:
    """4 张一批;整批不合格先不带图重排一次,仍不合格则这一批逐帧单发,下一批回到整批。"""
    paths = make_frames(tmp, 8)
    one = "原: あ\n译: 啊"
    four = "\n\n".join([one] * 4)
    chat, calls = _fake_chat([1], ["乱答一气", "乱答一气", one, one, one, one, four])
    old_b = settings.VISION_BATCH_IMAGES
    settings.VISION_BATCH_IMAGES = 4
    try:
        got = vision.read_translate(paths, {}, quiet=True, chat=chat, long=True)
    finally:
        settings.VISION_BATCH_IMAGES = old_b
    check(
        "整批失败先无图重排(4→0),再失败退回逐帧单发(1×4),下一批回到整批(4)",
        [c["images"] for c in calls] == [4, 0, 1, 1, 1, 1, 4],
        str([c["images"] for c in calls]),
    )
    check("回退后 8 帧全部回填", sorted(got) == list(range(8)), str(sorted(got)))
    check(
        "回退的单帧请求各带自己的帧号",
        all(f"第 {i}/8 帧" in calls[i + 1]["texts"][-1] for i in range(1, 5)),
        str([c["texts"][-1] for c in calls[1:5]]),
    )
    check(
        "批失败的两轮往返不留在历史里",
        not any("乱答一气" in h for h in calls[6]["history"]),
        str(calls[6]["history"]),
    )


def test_cache(tmp: Path) -> None:
    p = tmp / "vision-cache.json"
    meta = vision.cache_meta({"model": "vl"})
    vision.save_cache(p, {"frame_000001.jpg": [["あ", "啊"]]}, meta)
    check(
        "缓存读回",
        vision.load_cache(p, False, meta).get("frame_000001.jpg") == [["あ", "啊"]],
    )
    vision.save_cache(p, {"frame_000002.jpg": []}, meta)
    back = vision.load_cache(p, False, meta)
    check(
        "无字帧也记成「已读」(不重问)",
        back.get("frame_000002.jpg") == [],
        str(back),
    )
    import json

    p.write_text(
        json.dumps({"frame_000003.jpg": ["あ", "啊"], "__meta__": meta}),
        encoding="utf-8",
    )
    check(
        "旧格式缓存(整帧一条)读成一句",
        vision.load_cache(p, False, meta).get("frame_000003.jpg") == [["あ", "啊"]],
    )
    check("--force 清空缓存", vision.load_cache(p, True, meta) == {})
    check(
        "换模型缓存失效",
        vision.load_cache(p, False, vision.cache_meta({"model": "x"})) == {},
    )
    check(
        "换读图上下文缓存失效",
        vision.load_cache(p, False, vision.cache_meta({"model": "vl"}, "ctx-b")) == {},
    )
    bad = tmp / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    check("坏缓存不炸,当空处理", vision.load_cache(bad, False, meta) == {})


def test_vision_segments_from_cache(tmp: Path) -> None:
    """视觉整读段:缓存命中就不发请求,译文贴回合后的段。"""
    work = tmp / "work"
    extract_dir = tmp / "frames"
    extract_dir.mkdir(parents=True, exist_ok=True)
    paths = make_frames(extract_dir, 6)
    wd = pipeline.workdir.WorkDir.at(work)
    wd.screens.parent.mkdir(parents=True, exist_ok=True)
    spans = [(0, 1, 1), (2, 3, 3), (4, 5, 5)]
    key_idx = [k for _, _, k in spans]
    keys = [frames.frame_key(paths[k]) for k in key_idx]
    meta = vision.cache_meta({"model": settings.MODEL})
    vision.save_cache(
        wd.vision_cache,
        # 第 3 帧模型只给了原文、没给译文:段文本还在,译文留给文本翻译兜底
        {
            keys[0]: [["あ", "啊"]],
            keys[1]: [["い", "咦"]],
            keys[2]: [["う", ""]],
        },
        meta,
    )
    import jpsub.frames as frames_mod

    old_sel, old_frame = pipeline.select_keyframes, frames_mod.extract_frames
    pipeline.select_keyframes = lambda req, d, quiet: (
        [p for p in paths],
        spans,
        [None] * 6,
        [None] * 6,
        0.5,
        0.0,
    )
    frames_mod.extract_frames = lambda *a, **k: [p for p in paths]

    boom_calls: list[int] = []

    def boom(*a, **k):
        boom_calls.append(1)
        raise AssertionError("缓存命中时不该发请求")

    import jpsub.ai as ai_mod

    old_chat = ai_mod.chat
    old_ctx = vision.context_key
    vision.context_key = lambda **kw: ""
    ai_mod.chat = boom
    try:
        req = pipeline.ExtractRequest(
            video=Path("v.mp4"),
            work=work,
            crop=settings.CROP,
            fps=settings.FPS,
            vision=True,
        )
        segs, screens = pipeline.vision_segments(req, extract_dir, work)
    finally:
        pipeline.select_keyframes, frames_mod.extract_frames = old_sel, old_frame
        ai_mod.chat = old_chat
        vision.context_key = old_ctx
    check("缓存命中不出网", boom_calls == [], str(boom_calls))
    check(
        "段数与关键帧跨度一致",
        len(segs) == 3,
        str([(s.start, s.end, s.text) for s in segs]),
    )
    check("有原文的段贴上译文", segs[0].tr == "啊", str(segs[0].tr))
    check("无缓存帧的段留空交给文本翻译", segs[2].tr in (None, ""), str(segs[2].tr))
    check(
        "时间轴按帧序",
        [round(s.start, 2) for s in segs] == [0.0, 1.0, 2.0],
        str([round(s.start, 2) for s in segs]),
    )
    check(
        "屏一帧一条:屏带自己的区间,单句字幕是子项",
        [
            (
                round(sc.start, 2),
                round(sc.end, 2),
                [(round(s.start, 2), round(s.end, 2), s.text) for s in sc.segments],
            )
            for sc in screens
        ]
        == [
            (0.0, 1.0, [(0.0, 1.0, "あ")]),
            (1.0, 2.0, [(1.0, 2.0, "い")]),
            (2.0, 3.0, [(2.0, 3.0, "う")]),
        ],
        str([(round(sc.start, 2), round(sc.end, 2)) for sc in screens]),
    )


def test_multi_sentence_frame(tmp: Path) -> None:
    """一帧多句(模型拆句):同帧内按字数分时间,相邻帧同句合并成一段。"""
    work = tmp / "work"
    extract_dir = tmp / "frames"
    extract_dir.mkdir(parents=True, exist_ok=True)
    paths = make_frames(extract_dir, 2)
    wd = pipeline.workdir.WorkDir.at(work)
    wd.screens.parent.mkdir(parents=True, exist_ok=True)
    spans = [(0, 0, 0), (1, 1, 1)]
    meta = vision.cache_meta({"model": settings.MODEL})
    vision.save_cache(
        wd.vision_cache,
        {
            frames.frame_key(paths[0]): [["あ", "啊"], ["い", "咦"]],
            frames.frame_key(paths[1]): [["い", "咦"]],
        },
        meta,
    )
    import jpsub.ai as ai_mod
    import jpsub.frames as frames_mod

    old_chat = ai_mod.chat

    def _no_ai(*a, **k):
        raise AssertionError("视觉缓存应全覆盖:会真发 AI 请求")

    ai_mod.chat = _no_ai
    old_sel, old_frame = pipeline.select_keyframes, frames_mod.extract_frames
    old_ctx = vision.context_key
    vision.context_key = lambda **kw: ""
    pipeline.select_keyframes = lambda req, d, quiet: (
        [p for p in paths],
        spans,
        [None] * 2,
        [None] * 2,
        0.5,
        0.0,
    )
    frames_mod.extract_frames = lambda *a, **k: [p for p in paths]
    try:
        req = pipeline.ExtractRequest(
            video=Path("v.mp4"),
            work=work,
            crop=settings.CROP,
            fps=settings.FPS,
            vision=True,
        )
        segs, screens = pipeline.vision_segments(req, extract_dir, work)
    finally:
        pipeline.select_keyframes, frames_mod.extract_frames = old_sel, old_frame
        ai_mod.chat = old_chat
        vision.context_key = old_ctx
    check(
        "同帧两句拆成两段",
        [s.text for s in segs] == ["あ", "い"],
        str([(s.text, round(s.start, 2), round(s.end, 2)) for s in segs]),
    )
    check("同帧内时间按比例且首尾对齐", segs[0].start == 0.0 and segs[0].end == 0.25)
    check(
        "相邻帧同句合并成一段",
        segs[1].start == 0.25 and segs[1].end == 1.0 and segs[1].tr == "咦",
        str((segs[1].start, segs[1].end, segs[1].tr)),
    )
    check(
        "屏的子项是同帧单句字幕:屏时间不随拆句变,跨帧合并的段归重叠最长的屏",
        [
            (
                round(sc.start, 2),
                round(sc.end, 2),
                [(round(s.start, 2), round(s.end, 2), s.text) for s in sc.segments],
            )
            for sc in screens
        ]
        == [
            (0.0, 0.5, [(0.0, 0.25, "あ")]),
            (0.5, 1.0, [(0.25, 1.0, "い")]),
        ],
        str(
            [
                (sc.start, sc.end, [(s.start, s.end, s.text) for s in sc.segments])
                for sc in screens
            ]
        ),
    )


def test_repeated_page_merged(tmp: Path) -> None:
    """同一页被关键帧筛选切成相邻两段:读出的原句列表相同 → 并入前一屏并延区间。"""
    work = tmp / "work"
    extract_dir = tmp / "frames"
    extract_dir.mkdir(parents=True, exist_ok=True)
    paths = make_frames(extract_dir, 3)
    wd = pipeline.workdir.WorkDir.at(work)
    wd.screens.parent.mkdir(parents=True, exist_ok=True)
    spans = [(0, 1, 1), (2, 2, 2)]
    meta = vision.cache_meta({"model": settings.MODEL})
    vision.save_cache(
        wd.vision_cache,
        {
            frames.frame_key(paths[1]): [["あ", "啊"], ["い", "咦"]],
            # 后一段是同一页的重复关键帧,首句只带原文没带译文
            frames.frame_key(paths[2]): [["あ", ""], ["い", "咦"]],
        },
        meta,
    )
    import jpsub.ai as ai_mod
    import jpsub.frames as frames_mod

    old_chat = ai_mod.chat

    def _no_ai(*a, **k):
        raise AssertionError("视觉缓存应全覆盖:会真发 AI 请求")

    ai_mod.chat = _no_ai
    old_sel, old_frame = pipeline.select_keyframes, frames_mod.extract_frames
    old_ctx = vision.context_key
    vision.context_key = lambda **kw: ""
    pipeline.select_keyframes = lambda req, d, quiet: (
        [p for p in paths],
        spans,
        [None] * 3,
        [None] * 3,
        0.5,
        0.0,
    )
    frames_mod.extract_frames = lambda *a, **k: [p for p in paths]
    try:
        req = pipeline.ExtractRequest(
            video=Path("v.mp4"),
            work=work,
            crop=settings.CROP,
            fps=settings.FPS,
            vision=True,
        )
        segs, screens = pipeline.vision_segments(req, extract_dir, work)
    finally:
        pipeline.select_keyframes, frames_mod.extract_frames = old_sel, old_frame
        ai_mod.chat = old_chat
        vision.context_key = old_ctx
    check(
        "重复页并入一屏且区间延到后段末尾",
        [(round(sc.start, 2), round(sc.end, 2)) for sc in screens] == [(0.0, 1.5)],
        str([(sc.start, sc.end) for sc in screens]),
    )
    check(
        "子项在整屏区间按字数重分,不出现 0.038s 碎句",
        [(round(s.start, 2), round(s.end, 2), s.text) for s in segs]
        == [(0.0, 0.75, "あ"), (0.75, 1.5, "い")],
        str([(round(s.start, 2), round(s.end, 2), s.text) for s in segs]),
    )
    check(
        "重复页上缺的译文字段被前一段补齐",
        [s.tr for s in segs] == ["啊", "咦"],
        str([s.tr for s in segs]),
    )


def test_vision_segments_flush(tmp: Path) -> None:
    """整条读图链路:逐批落盘缓存形态是逐帧句对列表,无字帧记空列表。"""
    work = tmp / "work"
    extract_dir = tmp / "frames"
    extract_dir.mkdir(parents=True, exist_ok=True)
    paths = make_frames(extract_dir, 2)
    wd = pipeline.workdir.WorkDir.at(work)
    wd.screens.parent.mkdir(parents=True, exist_ok=True)
    spans = [(0, 0, 0), (1, 1, 1)]
    cfg = {"model": f"{settings.MODEL}", "api_key": "k", "api_base": "u"}
    meta = vision.cache_meta(cfg)
    chat, _ = _fake_chat([1], ["S:あ\nT:啊\nS:い\nT:咦\n\n0"])
    import jpsub.frames as frames_mod

    old_chat, old_sel, old_frame = (
        vision.ai.chat,
        pipeline.select_keyframes,
        frames_mod.extract_frames,
    )
    old_ctx = vision.context_key
    vision.context_key = lambda **kw: ""
    vision.ai.chat = chat
    pipeline.select_keyframes = lambda req, d, quiet: (
        [p for p in paths],
        spans,
        [None] * 2,
        [None] * 2,
        0.5,
        0.0,
    )
    frames_mod.extract_frames = lambda *a, **k: [p for p in paths]
    try:
        req = pipeline.ExtractRequest(
            video=Path("v.mp4"),
            work=work,
            crop=settings.CROP,
            fps=settings.FPS,
            vision=True,
            cfg=cfg,
        )
        pipeline.vision_segments(req, extract_dir, work)
    finally:
        vision.ai.chat, pipeline.select_keyframes, frames_mod.extract_frames = (
            old_chat,
            old_sel,
            old_frame,
        )
        vision.context_key = old_ctx
    back = vision.load_cache(wd.vision_cache, False, meta)
    check(
        "落盘缓存是逐帧句对列表(多句帧两项、无字帧空列表)",
        back.get(frames.frame_key(paths[0])) == [["あ", "啊"], ["い", "咦"]]
        and back.get(frames.frame_key(paths[1])) == [],
        str(back),
    )


def test_screen_written(tmp: Path) -> None:
    """屏结构写进 screens.json:屏是父项带起止秒,单句字幕是子项。

    视觉整读屏没有 text(模型拼不回整条);OCR 链路每段一屏且 text=段原文。"""
    import json

    from jpsub import handoff, workdir
    from jpsub.segment import Segment

    work = tmp / "work"
    segs = [Segment(0.0, 0.25, "あ", tr="啊"), Segment(0.25, 1.0, "い", tr="咦")]
    screens = [
        handoff.Screen(0.0, 0.5, segs[:1]),
        handoff.Screen(0.5, 1.0, segs[1:]),
    ]
    req = pipeline.ExtractRequest(video=Path("v.mp4"), work=work, quiet=True)
    pipeline.save_work(req, segs, work, fresh=True, screens=screens)
    wd = workdir.WorkDir.at(work)
    check(
        "screens.json 是屏套子项的结构",
        json.loads(wd.screens.read_text(encoding="utf-8"))
        == {
            "screens": [
                {
                    "start": 0.0,
                    "end": 0.5,
                    "segments": [{"start": 0.0, "end": 0.25, "text": "あ", "tr": "啊"}],
                },
                {
                    "start": 0.5,
                    "end": 1.0,
                    "segments": [{"start": 0.25, "end": 1.0, "text": "い", "tr": "咦"}],
                },
            ],
            "fps": settings.FPS,
        },
        wd.screens.read_text(encoding="utf-8"),
    )
    check(
        "视觉整读屏不带 text(模型拼不回整条)",
        [sc.text for sc in handoff.read_screens(wd.screens)] == [None, None],
        str([sc.text for sc in handoff.read_screens(wd.screens)]),
    )
    check(
        "展平成单句段(与传入的 segs 同内容)",
        [(s.start, s.end, s.text, s.tr) for s in handoff.read_segments(wd.screens)]
        == [(0.0, 0.25, "あ", "啊"), (0.25, 1.0, "い", "咦")],
    )
    # 换回 OCR 链路重识别:每段一屏、text=段原文;同键同原文的旧译文仍保留
    reocr = [Segment(0.0, 0.25, "あ"), Segment(0.25, 1.0, "い")]
    pipeline.save_work(req, reocr, work, fresh=True)
    ocr_screens = handoff.read_screens(wd.screens)
    check(
        "OCR 链路每段一屏且 text=段原文",
        [(sc.start, sc.end, sc.text, len(sc.segments)) for sc in ocr_screens]
        == [(0.0, 0.25, "あ", 1), (0.25, 1.0, "い", 1)],
        str([(sc.start, sc.end, sc.text) for sc in ocr_screens]),
    )
    check(
        "重识别同键同原文保留旧译文",
        [s.tr for s in handoff.flatten(ocr_screens)] == ["啊", "咦"],
        str([s.tr for s in handoff.flatten(ocr_screens)]),
    )
    check(
        "覆盖前备份了 screens.json",
        bool(wd.backup_names("screens.json")),
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "a").mkdir(exist_ok=True)
        test_load_frame(tmp / "a")
        test_workflow_pick()
        test_parse_blocks()
        test_system_prompt()
        for name, fn in (
            ("read", test_read_translate_sequential),
            ("conv", test_batches_share_one_conversation),
            ("batchlong", test_batch_size_by_long),
            ("split", test_split_retry),
            ("fail", test_single_frame_failure),
            ("conc", test_concurrency),
            ("hist", test_history_images_dropped),
            ("fb", test_batch_fallback),
            ("rt", test_batch_retry_success),
        ):
            sub = tmp / name
            sub.mkdir(exist_ok=True)
            fn(sub)
        (tmp / "c").mkdir(exist_ok=True)
        test_cache(tmp / "c")
        test_vision_segments_from_cache(tmp / "seg")
        (tmp / "multi").mkdir(exist_ok=True)
        test_multi_sentence_frame(tmp / "multi")
        (tmp / "rep").mkdir(exist_ok=True)
        test_repeated_page_merged(tmp / "rep")
        (tmp / "flush").mkdir(exist_ok=True)
        test_vision_segments_flush(tmp / "flush")
        (tmp / "sorig").mkdir(exist_ok=True)
        test_screen_written(tmp / "sorig")
    print(f"\n{_passed} passed, {_failed} failed")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
