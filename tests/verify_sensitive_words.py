"""敏感词表来源验收:只有文件、没有内置表、缺表报错。

用法:`.venv/bin/python tests/verify_sensitive_words.py`
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

passed = 0
failed = 0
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


def src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ---- A1:没有内置词表 ----


def check_no_builtin() -> None:
    from jpsub import sensitive

    stext = src("jpsub/sensitive.py")
    check("A1 sensitive.py 无 DEFAULT_WORDS", "DEFAULT_WORDS" not in stext)
    check("A1 模块无 DEFAULT_WORDS 属性", not hasattr(sensitive, "DEFAULT_WORDS"))

    # 旧内置表里的词条不得残留在代码中(它们只在 sensitive.txt 里)
    for word in ("エロ", "ホモ", "デカマラ", "ケツの穴", "ケツマンコ", "雄堕ち", "肛問"):
        check(f"A1 源码不含词条 {word}", word not in stext)

    # 词条只能来自文件:删掉词后不再命中
    tmp = Path(tempfile.mkdtemp(prefix="senswords-"))
    try:
        wf = tmp / "sensitive.txt"
        wf.write_text("# 注释\n虐待\n調教\n", encoding="utf-8")
        check("A1 词表文件内容即全部词条", sensitive.load_words(tmp) == ["虐待", "調教"])
        wf.write_text("# 注释\n調教\n", encoding="utf-8")
        check("A1 删词后该词不再生效", sensitive.load_words(tmp) == ["調教"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A2:找不到词表就报错 ----


def check_missing_raises() -> None:
    from jpsub import sensitive

    tmp = Path(tempfile.mkdtemp(prefix="senswords-"))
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

    tmp = Path(tempfile.mkdtemp(prefix="sensorder-"))
    real_prog = sensitive.program_words_file
    calls: list[str] = []
    try:
        video = tmp / "条目" / "条目.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"")

        from jpsub import ocr as ocr_mod

        real_engine = ocr_mod.make_engine
        real_segments = sensitive._segments_from_frames
        ocr_mod.make_engine = lambda: calls.append("make_engine")
        sensitive._segments_from_frames = lambda *a, **k: calls.append("_segments_from_frames") or []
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
        sensitive._segments_from_frames = real_segments
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A3:格式与优先级 ----


def check_format_and_priority() -> None:
    from jpsub import sensitive

    tmp = Path(tempfile.mkdtemp(prefix="senswords-"))
    try:
        work = tmp / "work"
        work.mkdir()
        (work / "sensitive.txt").write_text(
            "# 头注释\n\n  虐待  \n調教\n  # 缩进注释\n肛門\n", encoding="utf-8"
        )
        words = sensitive.load_words(work)
        check("A3 工作目录词表生效", words == ["虐待", "調教", "肛門"], str(words))
        check("A3 注释与空行被跳过", all(not w.startswith("#") for w in words), str(words))
        check("A3 行首尾空白被去掉", "虐待" in words, str(words))

        # 工作目录优先于程序目录
        prog = sensitive.program_words_file()
        check("A3 程序目录词表存在(入库前提)", prog.is_file(), str(prog))
        check("A3 工作目录优先于程序目录",
              sensitive.load_words(work) != sensitive.load_words(tmp),
              "两处结果相同,无法证明优先级")

        # 显式路径优先于两者
        other = tmp / "other.txt"
        other.write_text("自殺\n", encoding="utf-8")
        check("A3 显式路径优先", sensitive.load_words(work, other) == ["自殺"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A4:文档与帮助文案 ----


def check_docs() -> None:
    md = src("docs/mask.md")
    check("A4 docs/mask.md 不再提内置默认词表", "内置默认词表" not in md)
    check("A4 docs/mask.md 说明缺词表会报错", "报错" in md and "sensitive.txt" in md)
    ctext = src("jpsub/cli.py")
    check("A4 cli help 不再提内置词表", "都没有时用内置词表" not in ctext)
    cl = src("CHANGELOG.md")
    check("A4 CHANGELOG 记录", "DEFAULT_WORDS" in cl and "sensitive.txt" in cl)


# ---- A5:sensitive.txt 入库 ----


def check_tracked() -> None:
    r = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "sensitive.txt"],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    tracked = r.returncode == 0
    if not tracked:
        # 变更提交前允许未入库,但文件必须存在且能被读到
        check("A5 sensitive.txt 存在", (ROOT / "sensitive.txt").is_file())
        ok("A5 sensitive.txt 尚未入库(提交前正常)")
    else:
        check("A5 sensitive.txt 已入库", True)


# ---- A7:定位(切框/锚定/投票) ----


def _frame_with_lines(lines, path):
    """画一帧字幕图并返回其文字掩膜,供切框用例使用。"""
    from PIL import Image, ImageDraw, ImageFont

    from jpsub import sensitive

    font = None
    for cand in (
        "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        str(Path.home() / ".local/share/fonts/notosanscjk-regular.ttc"),
        "C:/Windows/Fonts/msyh.ttc",
    ):
        try:
            font = ImageFont.truetype(cand, 20)
            break
        except OSError:
            continue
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
        return sensitive._mask_of(im2.convert("RGB")), boxes


def check_split_box() -> None:
    """切框必须落在目标字上:全角/半角混排、行首符号都不能把词位带偏。"""
    import tempfile

    from jpsub import sensitive

    tmp = Path(tempfile.mkdtemp(prefix="senssplit-"))
    try:
        for line, word in (
            ("拓也特製媚薬", "媚薬"),
            ("ジャイアンは全裸のまま床に転がっている。", "全裸"),
            ("・特製媚薬（ピンク）", "媚薬"),
        ):
            jp = tmp / "f.jpg"
            mask, boxes = _frame_with_lines([line], jp)
            if mask is None:
                ok("A7 缺少日文字体,跳过切框用例")
                return
            box = boxes[0]
            i = line.index(word)
            got = sensitive._split_box(box, line, i, len(word), mask)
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
            plain = sensitive._split_box(box, line, i, len(word), None)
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
    units = [sensitive._char_width(c) for c in text]
    check("A7 半角字母算 0.5 字宽", units[0] == 0.5, str(units[:3]))
    check("A7 全角假名算 1 字宽", units[3] == 1.0, str(units[3]))


def check_anchor_rejects_stale() -> None:
    """画面换内容后 OCR 仍报旧文字时,锚定必须拒绝(不拿上一屏的坐标打码)。"""
    from jpsub import sensitive

    words = ["股間", "媚薬", "性欲"]
    rows = [("拓也は22世紀からやってきたネコ型ロボットドラえもん。", (9, 27, 507, 22))]
    check("A7 词不在画面行时锚定失败", sensitive._anchor(rows, words, "のび太は股間に手をやる。") is None)
    rows = [("のび太は股間に手をやる。", (12, 18, 216, 20))]
    got = sensitive._anchor(rows, words, "のび太は股間に手をやる。")
    check("A7 词与原文一致时锚定成功", got is not None and got[0] == rows[0][0], str(got))
    # 同屏更长的行中含该词(词后还接正文)照常锚定:切框按字符位置计算,词在长行中同样准确
    got = sensitive._anchor([("性欲増進剤", (19, 234, 108, 21))], words, "性欲増進剤")
    check("A7 长行里的词可锚定", got is not None, str(got))
    # 词条式短行(行首符号/词后括号说明)同样可锚定
    for line in ("●拓也特製媚薬", "拓也特製媚薬", "特製媚薬（ピンク）"):
        got = sensitive._anchor([(line, (19, 99, 200, 20))], words, "・拓也特製媚薬拓也が作った。")
        check(f"A7 词条短行可锚定 {line}", got is not None, str(got))


def check_vote() -> None:
    """跨帧投票:半数以上帧一致的行框才算数,单帧错位被丢掉。"""
    from jpsub import sensitive

    a = ("拓也は股間に手をやる。", (12, 18, 216, 20))
    b = ("性欲増進剤", (19, 234, 108, 21))
    voted = sensitive._vote_lines([[a], [a], [b]], ["股間", "性欲"])
    check("A7 多数帧一致的框保留", any(v[0] == a[0] for v in voted), str(voted))
    check("A7 单帧孤立的框被丢弃", all(v[0] != b[0] for v in voted), str(voted))
    single = sensitive._vote_lines([[a]], ["股間"])
    check("A7 单帧采样时原样返回", len(single) == 1, str(single))


def check_short_line_guard() -> None:
    """算法路径的短行保护:只放行容量与该词相称的行框,整屏行一律不出框。"""
    from jpsub import sensitive

    kept = sensitive._short_line_guard("・奴隷", ["奴隷"], [(0, 0, 40, 20)])
    check("A7 短行保护放行容量吻合的行", len(kept) == 1, str(kept))
    kept = sensitive._short_line_guard("・奴隷", ["奴隷"], [(0, 0, 592, 20)])
    check("A7 短行保护拒绝整屏行", kept == [], str(kept))
    kept = sensitive._short_line_guard("・奴隷\n二行目", ["奴隷"], [(0, 0, 40, 20)])
    check("A7 多行段不由短行保护接管", kept == [], str(kept))


def check_pure_ratio() -> None:
    """短行判据:命中字占该行可见字宽的比例。"""
    from jpsub import sensitive

    check("A7 整行即词比例高", sensitive._pure_ratio("拓也特製媚薬", "媚薬") > 0.3)
    check(
        "A7 长行里的词比例低于短行阈值",
        sensitive._pure_ratio("ジャイアンは全裸のまま床に転がっている。", "全裸")
        < sensitive.PURE_LINE_RATIO,
    )


# ---- A6:回归 ----


def check_regression() -> None:
    r = subprocess.run(
        [sys.executable, "-m", "py_compile", *map(str, sorted((ROOT / "jpsub").glob("*.py")))],
        capture_output=True, text=True,
    )
    check("A6 py_compile 全部模块", r.returncode == 0, r.stderr[-300:])
    for script in ("verify_port_tools.py", "verify_deman_split.py"):
        r = subprocess.run(
            [sys.executable, str(ROOT / "tests" / script)],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        check(f"A6 {script} 通过", r.returncode == 0, (r.stdout + r.stderr)[-300:])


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
            check_anchor_rejects_stale,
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
    print(f"\n通过 {passed} 项,失败 {failed} 项")
    if failures:
        print("  失败:" + "、".join(failures))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
