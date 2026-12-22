"""敏感词表来源验收:只有文件、没有内置表、缺表报错。

用法:`.venv/bin/python tests/verify_sensitive_words.py`
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

passed = 0
failed = 0
skipped = 0
failures: list[str] = []


def ok(name: str) -> None:
    global passed
    passed += 1
    print(f"[ok  ] {name}")


def fail(name: str, detail: str = "") -> None:
    global failed
    failed += 1
    failures.append(name)
    print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        ok(name)
    else:
        fail(name, detail)


def skip(name: str) -> None:
    """环境不满足而跳过:只打印,不计入通过项(否则缺字体的机器会假绿)。"""
    global skipped
    skipped += 1
    print(f"[skip] {name}")


# 宿主机日文字体候选:画字幕帧要用真 CJK 字形,否则掩膜/字宽断言没有意义
_CJK_FONTS = (
    "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/ipaexg/ipaexg.ttf",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "C:/Windows/Fonts/msyh.ttc",
)


def cjk_font(size: int = 20):
    """找一个能画日文的字体;找不到返回 None(调用方据此 skip,不算通过)。"""
    from PIL import ImageFont

    cands = [
        *_CJK_FONTS,
        str(Path.home() / ".local/share/fonts/notosanscjk-regular.ttc"),
    ]
    for cand in cands:
        try:
            return ImageFont.truetype(cand, size)
        except OSError:
            continue
    fc = shutil.which("fc-match")  # 字体装在别处时的兜底:问 fontconfig 要日文字体
    if fc:
        try:
            r = subprocess.run(
                [fc, "-f", "%{file}", ":lang=ja"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode == 0 and r.stdout.strip():
                return ImageFont.truetype(r.stdout.strip(), size)
        except OSError, subprocess.SubprocessError:
            pass
    return None


def src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ---- A1:没有内置词表 ----


def check_no_builtin() -> None:
    from jpsub import sensitive

    stext = src("jpsub/sensitive.py")
    check("A1 sensitive.py 无 DEFAULT_WORDS", "DEFAULT_WORDS" not in stext)
    check("A1 模块无 DEFAULT_WORDS 属性", not hasattr(sensitive, "DEFAULT_WORDS"))

    # 旧内置表里的词条不得残留在代码中(它们只在 sensitive.txt 里)
    for word in (
        "エロ",
        "ホモ",
        "デカマラ",
        "ケツの穴",
        "ケツマンコ",
        "雄堕ち",
        "肛問",
    ):
        check(f"A1 源码不含词条 {word}", word not in stext)

    # 词条只能来自文件:删掉词后不再命中
    tmp = Path(harness.scratch(prefix="senswords-"))
    try:
        wf = tmp / "sensitive.txt"
        wf.write_text("# 注释\n虐待\n調教\n", encoding="utf-8")
        check(
            "A1 词表文件内容即全部词条", sensitive.load_words(tmp) == ["虐待", "調教"]
        )
        wf.write_text("# 注释\n調教\n", encoding="utf-8")
        check("A1 删词后该词不再生效", sensitive.load_words(tmp) == ["調教"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A2:找不到词表就报错 ----


def check_missing_raises() -> None:
    from jpsub import sensitive

    tmp = Path(harness.scratch(prefix="senswords-"))
    real_prog = sensitive.program_words_file
    try:
        # 让「程序目录词表」指向不存在的路径,全程不碰仓库里的 sensitive.txt
        sensitive.program_words_file = lambda: tmp / "没有程序词表.txt"
        try:
            sensitive.load_words(tmp)
            fail("A2 无词表时 SystemExit")
        except SystemExit as e:
            msg = str(e)
            check("A2 无词表时 SystemExit", True)
            check("A2 文案含「找不到敏感词表」", "找不到敏感词表" in msg, msg)
            check("A2 文案提到 --sensitive-words", "--sensitive-words" in msg, msg)

        # 只有注释/空行,等同没有词表
        (tmp / "sensitive.txt").write_text("# 只有注释\n\n   \n", encoding="utf-8")
        try:
            sensitive.load_words(tmp)
            fail("A2 词表只有注释时也报错")
        except SystemExit:
            check("A2 词表只有注释时也报错", True)
    finally:
        sensitive.program_words_file = real_prog

    # 显式 --sensitive-words 指向不存在的文件:报错且不回退
    (tmp / "sensitive.txt").write_text("虐待\n", encoding="utf-8")
    try:
        sensitive.load_words(tmp, tmp / "没有这个文件.txt")
        fail("A2 显式路径不存在时报错(不回退)")
    except SystemExit as e:
        check("A2 显式路径不存在时报错(不回退)", "没有这个文件.txt" in str(e), str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_words_checked_before_ocr() -> None:
    """缺词表必须在任何 OCR 调用之前失败(不能烧掉一轮额度再报错)。"""
    from jpsub import sensitive

    tmp = Path(harness.scratch(prefix="sensorder-"))
    real_prog = sensitive.program_words_file
    calls: list[str] = []
    try:
        video = tmp / "条目" / "条目.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"")

        from jpsub import ocr as ocr_mod

        real_engine = ocr_mod.make_engine
        real_segments = sensitive.segments_from_frames
        ocr_mod.make_engine = lambda: calls.append("make_engine")
        sensitive.segments_from_frames = lambda *a, **k: (
            calls.append("segments_from_frames") or []
        )
        sensitive.program_words_file = lambda: tmp / "没有程序词表.txt"
        try:
            sensitive.detect(video, tmp / "条目", words_file_path=tmp / "没有.txt")
            fail("A2 缺词表时 detect 报错")
        except SystemExit:
            check("A2 缺词表时 detect 报错", True)
        check("A2 缺词表时不调用任何 OCR", calls == [], str(calls))
    finally:
        sensitive.program_words_file = real_prog
        ocr_mod.make_engine = real_engine
        sensitive.segments_from_frames = real_segments
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A3:格式与优先级 ----


def check_format_and_priority() -> None:
    from jpsub import sensitive

    tmp = Path(harness.scratch(prefix="senswords-"))
    try:
        work = tmp / "work"
        work.mkdir()
        (work / "sensitive.txt").write_text(
            "# 头注释\n\n  虐待  \n調教\n  # 缩进注释\n肛門\n", encoding="utf-8"
        )
        words = sensitive.load_words(work)
        check("A3 工作目录词表生效", words == ["虐待", "調教", "肛門"], str(words))
        check(
            "A3 注释与空行被跳过", all(not w.startswith("#") for w in words), str(words)
        )
        check("A3 行首尾空白被去掉", "虐待" in words, str(words))

        # 工作目录优先于程序目录
        prog = sensitive.program_words_file()
        check("A3 程序目录词表存在(入库前提)", prog.is_file(), str(prog))
        check(
            "A3 工作目录优先于程序目录",
            sensitive.load_words(work) != sensitive.load_words(tmp),
            "两处结果相同,无法证明优先级",
        )

        # 显式路径优先于两者
        other = tmp / "other.txt"
        other.write_text("自殺\n", encoding="utf-8")
        check("A3 显式路径优先", sensitive.load_words(work, other) == ["自殺"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A4:文档与帮助文案 ----


def check_docs() -> None:
    md = src("archive/mask.md")
    check("A4 archive/mask.md 不再提内置默认词表", "内置默认词表" not in md)
    check("A4 archive/mask.md 说明缺词表会报错", "报错" in md and "sensitive.txt" in md)
    ctext = src("jpsub/cli.py")
    check("A4 cli help 不再提内置词表", "都没有时用内置词表" not in ctext)
    cl = src("CHANGELOG.md")
    check("A4 CHANGELOG 记录", "DEFAULT_WORDS" in cl and "sensitive.txt" in cl)


# ---- A5:sensitive.txt 入库 ----


def check_tracked() -> None:
    r = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "sensitive.txt"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    tracked = r.returncode == 0
    listed = r.stdout.strip() == "sensitive.txt"
    if tracked:
        check("A5 sensitive.txt 已入库", listed, r.stdout.strip())
    else:
        # 变更提交前允许未入库,但文件必须存在(可失败,不再无条件 ok)
        check(
            "A5 sensitive.txt 存在(尚未入库,提交前正常)",
            (ROOT / "sensitive.txt").is_file(),
        )


# ---- A7:定位(切框/锚定/投票) ----


def _frame_with_lines(lines, path):
    """画一帧字幕图并返回其文字掩膜,供切框用例使用。"""
    from PIL import Image, ImageDraw

    from jpsub import sensitive

    font = cjk_font(20)
    if font is None:
        return None, None
    im = Image.new("RGB", (640, 120), (40, 40, 40))
    d = ImageDraw.Draw(im)
    boxes = []
    for i, line in enumerate(lines):
        y = 20 + i * 30
        d.text((20, y), line, font=font, fill=(255, 255, 255))
        b = d.textbbox((20, y), line, font=font)
        boxes.append((b[0], b[1], b[2] - b[0], b[3] - b[1]))
    im.save(path)
    with Image.open(path) as im2:
        return sensitive.mask_of(im2.convert("RGB")), boxes


def check_split_box() -> None:
    """切框必须落在目标字上:全角/半角混排、行首符号都不能把词位带偏。"""

    from jpsub import sensitive

    tmp = Path(harness.scratch(prefix="senssplit-"))
    try:
        for line, word in (
            ("拓也特製媚薬", "媚薬"),
            ("ジャイアンは全裸のまま床に転がっている。", "全裸"),
            ("・特製媚薬（ピンク）", "媚薬"),
        ):
            jp = tmp / "f.jpg"
            mask, boxes = _frame_with_lines([line], jp)
            if mask is None:
                skip("A7 宿主机无日文字体,切框用例未执行")
                return
            box = boxes[0]
            i = line.index(word)
            got = sensitive.split_box(box, line, i, len(word), mask)
            check(
                f"A7 {word} 切框落在行框内",
                box[0] <= got[0] and got[0] + got[2] <= box[0] + box[2] + 8,
                f"{got} box={box}",
            )
            # 框宽换算成字数应与词长相称(误差 ≤1.2 字);超出则说明框压到邻字或未覆盖整词
            cap = got[2] / (sensitive.FONT_RATIO * max(1, got[3]))
            check(
                f"A7 {word} 框宽与词长相称({cap:.1f} vs {len(word)})",
                abs(cap - len(word)) <= 1.2,
                f"{got} cap={cap:.2f}",
            )
            plain = sensitive.split_box(box, line, i, len(word), None)
            check(
                f"A7 {word} 用掩膜后与纯比例不同(掩膜生效)",
                mask is not None and got != plain,
                f"{got} vs {plain}",
            )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_split_box_halfwidth() -> None:
    """半角括号/拉丁字母按 0.5 字宽计,否则同一行里全角与半角混排时词位会漂移。"""
    from jpsub import sensitive

    text = "ABC媚薬です"
    units = [sensitive.char_width(c) for c in text]
    check("A7 半角字母算 0.5 字宽", units[0] == 0.5, str(units[:3]))
    check("A7 全角假名算 1 字宽", units[3] == 1.0, str(units[3]))


def _line_frame(line: str, path, *, pad: int = 6):
    """画一行字,返回 (文字掩膜, 模拟 OCR 行框, 字位真值函数);无日文字体时返回 None。

    行框上下各留 `pad` 像素并左右留 4px,复现含位置版 OCR 的真实行框:它包住字形外加
    描边与留白,比字形高,正是「按 0.9×行高估字宽」系统性偏大的场景。"""
    from PIL import Image, ImageDraw

    from jpsub import sensitive

    font = cjk_font(20)
    if font is None:
        return None
    x, y = 30, 150  # 画布按 640x360 真实素材尺寸:算法行框的高度上限按帧高比例算
    im = Image.new("RGB", (640, 360), (30, 30, 30))
    d = ImageDraw.Draw(im)
    d.text((x, y), line, font=font, fill=(255, 255, 255))
    ink = d.textbbox((x, y), line, font=font)
    box = (
        x - 4,
        ink[1] - pad,
        round(d.textlength(line, font=font)) + 8,
        ink[3] - ink[1] + 2 * pad,
    )
    im.save(path)
    with Image.open(path) as im2:
        mask = sensitive.mask_of(im2.convert("RGB"))

    def char_x(k: int) -> float:
        """第 k 个字在画面上的真实 x(等宽 CJK 下逐字累加文本宽度)。"""
        return x + d.textlength(line[:k], font=font)

    return mask, box, char_x


def check_split_box_follows_ink() -> None:
    """行框含留白时,字宽按行内实测墨迹算,不能按 0.9×行高——后者按字符序号累加会右偏。"""

    from jpsub import sensitive

    tmp = Path(harness.scratch(prefix="senswidth-"))
    try:
        got = _line_frame("雄膣山太郎の野望", tmp / "f.jpg")
        if got is None:
            skip("A8 宿主机无日文字体,实测字宽用例未执行")
            return
        mask, box, char_x = got
        check("A8 行框内的文字掩膜可用", mask is not None)
        truth_l, truth_r = char_x(0), char_x(2)
        # 只有「0.9×行高 大于真实字宽」时旧口径才会偏右;字体字形已占满行框的机器
        # 复现不出这个场景,跳过位置断言而不是假失败
        unit_font = sensitive.FONT_RATIO * box[3]
        unit_true = (truth_r - truth_l) / 2
        if unit_font <= unit_true + 1:
            skip(
                f"A8 该字体行框无额外留白({unit_font:.1f} ≤ 真字宽 {unit_true:.1f}),"
                "切框位置用例未执行"
            )
            return
        code = sensitive.split_box(box, "雄膣山太郎の野望", 0, 2, mask)
        drift = (code[0] + code[2] / 2) - (truth_l + truth_r) / 2
        check(
            f"A8 行框含留白时切框中心与词位偏差 {drift:+.1f}px(≤4)",
            abs(drift) <= 4,
            f"box={code} truth={truth_l:.1f}~{truth_r:.1f} (0.9×行高 {unit_font:.1f} > 真字宽 {unit_true:.1f})",
        )
        # 行末 `。`/行首 `・` 的墨迹只有几个像素,却各占一个全角字位:漏扣分母会让字宽
        # 估小、行末词左偏近 1 个字(实测 `雄膣山太郎の野望。` 从 20.0 掉到 17.8)
        for line, word in (
            ("雄膣山太郎の野望。", "野望"),
            ("・拓也特製媚薬", "媚薬"),
            ("のび太は股間に手をやる。", "やる"),
        ):
            frame = _line_frame(line, tmp / "g.jpg")
            if frame is None:
                skip(f"A8 {line!r} 宿主机无日文字体,该行未执行")
                continue
            m2, box2, cx = frame
            i = line.index(word)
            got2 = sensitive.split_box(box2, line, i, len(word), m2)
            tl, tr = cx(i), cx(i + len(word))
            d2 = (got2[0] + got2[2] / 2) - (tl + tr) / 2
            check(
                f"A8 {line!r} 的 {word} 偏差 {d2:+.1f}px(≤4)",
                abs(d2) <= 4,
                f"box={got2} truth={tl:.1f}~{tr:.1f}",
            )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_no_numpy() -> None:
    """没有 numpy(可选依赖)时掩膜与算法行框仍可用,否则定位静默退化成按行高等分。"""

    from PIL import Image

    from jpsub import sensitive

    tmp = Path(harness.scratch(prefix="sensnonp-"))
    saved = sys.modules.get("numpy", "missing")
    sys.modules["numpy"] = None  # import numpy -> ImportError
    try:
        got = _line_frame("肛門を見る。", tmp / "f.jpg")
        if got is None:
            skip("A8 宿主机无日文字体,无 numpy 用例未执行")
            return
        check("A8 无 numpy 时文字掩膜可用", got[0] is not None)
        with Image.open(tmp / "f.jpg") as im:
            boxes = sensitive.line_boxes(im.convert("RGB"))
        check("A8 无 numpy 时算法行框可用", len(boxes) >= 1, str(boxes))
    finally:
        if saved == "missing":
            sys.modules.pop("numpy", None)
        else:
            sys.modules["numpy"] = saved
        shutil.rmtree(tmp, ignore_errors=True)


def check_long_screen_window() -> None:
    """长句模式:一屏文字被按句长比例拆成多段,打码时间必须取整屏(拆句前段)区间。

    实测素材(ウマで狂ったあと):15.0~53.5s 这一屏在 screens.json 里被拆成 15~32 /
    32~37.7 / 37.7~47.1 / 47.1~53.5 四段,按段给时间时命中词只盖到 32.0 就断。"""

    from jpsub import handoff, sensitive, workdir
    from jpsub.segment import Segment

    segs = [
        Segment(15.0, 32.0, "一"),
        Segment(32.0, 37.7, "二"),
        Segment(37.7, 53.5, "三"),
    ]
    spans = [(0.0, 15.0), (15.0, 53.5), (53.5, 84.0)]

    def win(seg, sp, dur=1300.0, margin=0.5):
        return tuple(round(v, 2) for v in sensitive.hit_window(seg, sp, dur, margin))

    # 区间两端必须外扩:段边界来自 OCR 抽帧,夹到边界就会「正好从文字出现那一帧开始」
    check(
        "A9 长句模式取整屏区间并两端外扩",
        win(segs[1], spans) == (14.5, 54.0),
        str(win(segs[1], spans)),
    )
    check(
        "A9 同屏的相邻句得到同一区间",
        win(segs[0], spans) == win(segs[1], spans) == win(segs[2], spans),
        f"{win(segs[0], spans)} / {win(segs[1], spans)} / {win(segs[2], spans)}",
    )
    check(
        "A9 非长句模式按段边界两端外扩",
        win(segs[1], None) == (31.5, 38.2),
        str(win(segs[1], None)),
    )
    check(
        "A9 余量取一个抽帧间隔时外扩更宽",
        win(segs[1], spans, margin=1.0) == (14.0, 54.5),
        str(win(segs[1], spans, margin=1.0)),
    )
    check(
        "A9 区间夹在片长内",
        win(Segment(0.2, 1299.9, "x"), None, margin=1.0) == (0.0, 1300.0),
    )
    lone = Segment(200.0, 210.0, "x")  # 段与整屏表无重叠 → 不套用整屏区间
    check(
        "A9 段与整屏无重叠时退回段边界",
        win(lone, spans) == (199.5, 210.5),
        str(win(lone, spans)),
    )

    tmp = Path(harness.scratch(prefix="senslong-"))
    try:
        wd = workdir.WorkDir.at(tmp)
        wd.write_screens([handoff.Screen(15.0, 53.5, segs, text="一二三")])
        check(
            "A9 屏区间从 screens.json 读出",
            [(sc.start, sc.end) for sc in wd.read_screens()] == [(15.0, 53.5)],
        )
        check(
            "A9 拆句屏标记为已拆句且展平三段",
            handoff.is_split(wd.read_screens())
            and len(handoff.flatten(wd.read_screens())) == 3,
        )
        saved_fps = sensitive.settings.FPS
        sensitive.settings.FPS = 2.0  # 显式固定,不依赖用户 .env 的 FPS
        try:
            check(
                "A9 没有 OCR 缓存时余量退回 settings.FPS",
                abs(sensitive.ocr_frame_dur(tmp) - 0.5) < 1e-9,
                str(sensitive.ocr_frame_dur(tmp)),
            )
        finally:
            sensitive.settings.FPS = saved_fps
        wd.ocr_cache.write_text(
            json.dumps({"__meta__": {"geom": {"fps": 1.0}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        check(
            "A9 余量取缓存里的抽帧间隔",
            sensitive.ocr_frame_dur(tmp) == 1.0,
            str(sensitive.ocr_frame_dur(tmp)),
        )
        saved_pad = sensitive.settings.SENSITIVE_PAD
        try:
            sensitive.settings.SENSITIVE_PAD = 3.0
            check(
                "A9 未指定 pad 时取 .env 的 SENSITIVE_PAD",
                sensitive.margin(tmp, None) == 3.0,
                str(sensitive.margin(tmp, None)),
            )
        finally:
            sensitive.settings.SENSITIVE_PAD = saved_pad
        # 默认值断言查源码声明(用户 .env 可覆盖运行时值,不能直接断言运行时)
        check(
            "A9 SENSITIVE_PAD 默认 1.0(settings 声明)",
            "SENSITIVE_PAD = 1.0" in src("jpsub/settings.py")
            and sensitive.settings.SENSITIVE_PAD > 0,
            str(sensitive.settings.SENSITIVE_PAD),
        )
        check("A9 命令行 pad 优先于 .env", sensitive.margin(tmp, 2.5) == 2.5)
        check(
            "A9 pad 小于抽帧间隔时按抽帧间隔",
            sensitive.margin(tmp, 0.2) == 1.0,
            str(sensitive.margin(tmp, 0.2)),
        )
        got = [(sc.start, sc.end) for sc in wd.read_screens()]
        check(
            "A9 拆句屏整屏区间用于命中",
            win(segs[1], got) == (14.5, 54.0),
            str(win(segs[1], got)),
        )
        wd.write_screens(
            [
                handoff.Screen(15.0, 32.0, [segs[0]], text="一"),
                handoff.Screen(32.0, 53.5, segs[1:], text="二三"),
            ],
        )
        screens = wd.read_screens()
        check(
            "A9 两屏各自的区间各归各的",
            [(sc.start, sc.end) for sc in screens] == [(15.0, 32.0), (32.0, 53.5)],
            str([(sc.start, sc.end) for sc in screens]),
        )
        check("A9 屏 text 随屏保存", [sc.text for sc in screens] == ["一", "二三"])
        check(
            "A9 各屏区间分别用于命中",
            win(screens[0].segments[0], [(sc.start, sc.end) for sc in screens])
            == (14.5, 32.5),
        )
        stext = src("jpsub/sensitive.py")
        check(
            "A9 不再依赖 segments.orig.json/read_meta/_screen_spans",
            all(
                tok not in stext
                for tok in ("segments_orig", "read_meta", "_screen_spans")
            ),
        )
        check(
            "A9 文案只提 screens.json",
            "segments.json" not in stext and "screens.json" in stext,
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_anchor_rejects_stale() -> None:
    """画面换内容后 OCR 仍报旧文字时,锚定必须拒绝(不拿上一屏的坐标打码)。"""
    from jpsub import sensitive

    words = ["股間", "媚薬", "性欲"]
    rows = [("拓也は22世紀からやってきたネコ型ロボットドラえもん。", (9, 27, 507, 22))]
    check(
        "A7 词不在画面行时锚定失败",
        sensitive.anchor(rows, words, "のび太は股間に手をやる。") == [],
    )
    rows = [("のび太は股間に手をやる。", (12, 18, 216, 20))]
    got = sensitive.anchor(rows, words, "のび太は股間に手をやる。")
    check(
        "A7 词与原文一致时锚定成功", len(got) == 1 and got[0][0] == rows[0][0], str(got)
    )
    # 同屏更长的行中含该词(词后还接正文)照常锚定:切框按字符位置计算,词在长行中同样准确
    got = sensitive.anchor([("性欲増進剤", (19, 234, 108, 21))], words, "性欲増進剤")
    check("A7 长行里的词可锚定", len(got) == 1, str(got))
    # 词条式短行(行首符号/词后括号说明)同样可锚定
    for line in ("●拓也特製媚薬", "拓也特製媚薬", "特製媚薬（ピンク）"):
        got = sensitive.anchor(
            [(line, (19, 99, 200, 20))], words, "・拓也特製媚薬拓也が作った。"
        )
        check(f"A7 词条短行可锚定 {line}", len(got) == 1, str(got))


def check_anchor_keeps_all_lines() -> None:
    """一屏多行、多行各有命中词时含位置版路径必须逐行保留。

    早期 `anchor` 只返回坐标最靠上的一行,下方各行的命中词整行漏框(实测 sm46329856
    84~123.5s 一屏:第 2 行「雄膣/穴/精液」出框、第 4 行「肛門」没框)。
    """
    from jpsub import sensitive

    words = ["雄膣", "精液", "肛門"]
    row2 = (
        "いずれ後悔するよ雄膣の穴から精液らした俺に会っちゃったこと。",
        (153, 37, 400, 24),
    )
    row4 = (
        "ドチャーオは愛想笑いをして、拓也の肛門から聞こえてくる異音をかき消す。",
        (10, 132, 590, 24),
    )
    text = row2[0] + "\n" + row4[0]
    got = sensitive.anchor(
        [row4, row2], words, text
    )  # 下方行放前面,验证不只取第一条/最靠上一行
    check("A7 含位置版保留所有命中行", len(got) == 2, str(got))
    check("A7 含位置版不只取最靠上一行", any("肛門" in ln for ln, _ in got), str(got))
    boxes = sensitive.word_boxes(got, words, None)
    check("A7 多行命中逐行切框", len(boxes) >= 3, str(boxes))
    check(
        "A7 下方行的词框落在该行 y 上",
        any(b[1] == row4[1][1] for b in boxes),
        str(boxes),
    )
    # 旧屏核对仍生效:段原文不含「肛門」时该行必须被拒
    check("A7 多行锚定仍拒绝旧屏行", sensitive.anchor([row4], words, "别的内容") == [])


def check_vote() -> None:
    """跨帧投票:半数以上帧一致的行框才算数,单帧错位被丢掉。"""
    from jpsub import sensitive

    a = ("拓也は股間に手をやる。", (12, 18, 216, 20))
    b = ("性欲増進剤", (19, 234, 108, 21))
    voted = sensitive.vote_lines([[a], [a], [b]], ["股間", "性欲"])
    check("A7 多数帧一致的框保留", any(v[0] == a[0] for v in voted), str(voted))
    check("A7 单帧孤立的框被丢弃", all(v[0] != b[0] for v in voted), str(voted))
    single = sensitive.vote_lines([[a]], ["股間"])
    check("A7 单帧采样时原样返回", len(single) == 1, str(single))


def check_short_line_guard() -> None:
    """算法路径的短行保护:只放行容量与该词相称的行框,整屏行一律不出框。"""
    from jpsub import sensitive

    kept = sensitive.short_line_guard("・奴隷", ["奴隷"], [(0, 0, 40, 20)])
    check("A7 短行保护放行容量吻合的行", len(kept) == 1, str(kept))
    kept = sensitive.short_line_guard("・奴隷", ["奴隷"], [(0, 0, 592, 20)])
    check("A7 短行保护拒绝整屏行", kept == [], str(kept))
    kept = sensitive.short_line_guard("・奴隷\n二行目", ["奴隷"], [(0, 0, 40, 20)])
    check("A7 多行段不由短行保护接管", kept == [], str(kept))


def check_pure_ratio() -> None:
    """短行判据:命中字占该行可见字宽的比例。"""
    from jpsub import sensitive

    check("A7 整行即词比例高", sensitive.pure_ratio("拓也特製媚薬", "媚薬") > 0.3)
    check(
        "A7 长行里的词比例低于短行阈值",
        sensitive.pure_ratio("ジャイアンは全裸のまま床に転がっている。", "全裸")
        < sensitive.PURE_LINE_RATIO,
    )


# ---- A6:回归 ----


def check_regression() -> None:
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "py_compile",
            *map(str, sorted((ROOT / "jpsub").glob("*.py"))),
        ],
        capture_output=True,
        text=True,
    )
    check("A6 py_compile 全部模块", r.returncode == 0, r.stderr[-300:])
    # 不再嵌套跑别的验收脚本(整跑由 tests/run_all.py 负责,嵌套会重复跑);
    # 改为证明这些脚本都在 precommit 映射里,改对应模块时一定会跑。
    for script in ("verify_port_tools.py", "verify_deman_split.py"):
        check(
            f"A6 {script} 由 precommit 映射驱动",
            (ROOT / "tests" / script).is_file() and bool(harness.triggers(script)),
            "脚本不存在或映射缺失",
        )


def main() -> int:
    only = None
    argv = sys.argv[1:]
    if "--only" in argv:
        only = argv[argv.index("--only") + 1]
    groups = {
        "builtin": [check_no_builtin],
        "missing": [check_missing_raises, check_words_checked_before_ocr],
        "priority": [check_format_and_priority],
        "docs": [check_docs],
        "tracked": [check_tracked],
        "locate": [
            check_split_box,
            check_split_box_halfwidth,
            check_split_box_follows_ink,
            check_no_numpy,
            check_long_screen_window,
            check_anchor_rejects_stale,
            check_anchor_keeps_all_lines,
            check_vote,
            check_short_line_guard,
            check_pure_ratio,
        ],
        "regression": [check_regression],
    }
    for name, fns in groups.items():
        if only and name != only:
            continue
        for fn in fns:
            fn()
    print(f"\n通过 {passed} 项,失败 {failed} 项,跳过 {skipped} 项")
    if failures:
        print("  失败:" + "、".join(failures))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
