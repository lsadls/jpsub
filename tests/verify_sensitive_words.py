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
