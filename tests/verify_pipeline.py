"""验收检查:pipeline module 的请求对象接口与阶段实现。

用法: ``.venv/bin/python tests/verify_pipeline.py``;全部通过时退出码 0。
覆盖 brief 的 A1-A7:
- A1 请求对象 + 阶段入口齐全,pipeline 不依赖 argparse / 不 import cli;
- A2 home.py / edit.py 不再经命令行解析与 cli 阶段私有函数;
- A3 进程内 pipeline.render(RenderRequest) 直接产出 ASS;
- A4 ASS / BCC 与重构前捕获的 golden 逐字节相同;
- A5 status / render 子命令的退出码与 stdout 与 golden 一致;
- A6 已有 segments.json 时不调用 OCR 引擎,force=True 时才调用;
- A7 全包 py_compile 通过,且既有验收脚本仍通过。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jpsub import pipeline, settings  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "pipeline_golden"
WORK_NAME = "golden_case_sm12345"  # 条目名:渲染产物应为 golden_case.ass
PY = sys.executable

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


def _make_work() -> Path:
    """按 golden 捕获时的布局铺一个工作目录。"""
    tmp = Path(tempfile.mkdtemp(prefix="jpsub_pipeline_"))
    work = tmp / WORK_NAME
    hidden = work / ".jpsub"
    hidden.mkdir(parents=True)
    for name in ("segments.json", "cache.json", "style.json"):
        shutil.copy2(FIX / name, hidden / name)
    shutil.copy2(FIX / "info.txt", work / "info.txt")
    return work


def _run_cli(*argv: str) -> tuple[int, str]:
    """跑一次命令行入口,返回 (退出码, stdout)。"""
    code = "import sys; from jpsub.cli import main; main(sys.argv[1:])"
    p = subprocess.run(
        [PY, "-c", code, *argv], capture_output=True, text=True, cwd=ROOT
    )
    return p.returncode, p.stdout


def check_a1_interface() -> None:
    src = (ROOT / "jpsub" / "pipeline.py").read_text(encoding="utf-8")
    for name in (
        "class ExtractRequest",
        "class TranslateRequest",
        "class RenderRequest",
        "class RunRequest",
        "def extract(",
        "def translate(",
        "def render(",
        "def run(",
    ):
        check(f"A1 声明 {name}", name in src)
    check("A1 不 import argparse", "import argparse" not in src)
    check("A1 不出现 parse_args", "parse_args" not in src)
    check("A1 不读 args.* 属性", "args." not in src)
    # 依赖方向:pipeline 不能反向依赖 cli(否则 stage 与 adapter 又会缠在一起)
    p = subprocess.run(
        [
            PY,
            "-c",
            "import sys, jpsub.pipeline;"
            "print('jpsub.cli' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    check("A1 pipeline 不间接导入 cli", p.stdout.strip() == "False", p.stdout.strip())


def check_a2_callers() -> None:
    for mod in ("home.py", "edit.py"):
        src = (ROOT / "jpsub" / mod).read_text(encoding="utf-8")
        for bad in ("parse_args(", "cli._extract", "cli._translate", "cli._render"):
            check(f"A2 {mod} 不含 {bad}", bad not in src)


def check_a3_a4_golden() -> None:
    work = _make_work()
    try:
        out = pipeline.render(pipeline.RenderRequest(work=work, quiet=True))
        check("A3 进程内渲染产出 ASS", out == work / "golden_case.ass", str(out))
        check(
            "A3 ASS 文件已落盘",
            out.is_file() and out.stat().st_size > 0,
            str(out),
        )
        check(
            "A4 ASS 与 golden 逐字节相同",
            out.read_bytes() == (FIX / "expected.ass").read_bytes(),
        )
        bcc = pipeline.render(pipeline.RenderRequest(work=work, bcc=True, quiet=True))
        check("A4 BCC 路径", bcc == work / "golden_case.bcc", str(bcc))
        check(
            "A4 BCC 与 golden 逐字节相同",
            bcc.read_bytes() == (FIX / "expected.bcc").read_bytes(),
        )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def check_a5_commands() -> None:
    """status / render / render --bcc 的退出码与 stdout 与重构前一致。"""
    expected = json.loads((FIX / "expected_commands.json").read_text(encoding="utf-8"))
    work = _make_work()
    try:
        for key, argv in (
            ("status", ("status", str(work))),
            ("render", ("render", str(work))),
            ("bcc", ("render", str(work), "--bcc")),
        ):
            code, out = _run_cli(*argv)
            want = expected[key]
            got = out.replace(str(work), "<WORK>")
            check(f"A5 {key} 退出码 {want['exit']}", code == want["exit"], str(code))
            check(
                f"A5 {key} stdout 与 golden 相同",
                got == want["stdout"],
                f"got={got!r}",
            )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


class _FakeEngine:
    """假 OCR 引擎:只数调用次数,返回空文本(无字画面)。"""

    def __init__(self) -> None:
        self.calls = 0

    def run(self, path: Path) -> str:
        self.calls += 1
        return ""


def _tiny_video(dirpath: Path) -> Path:
    """用 ffmpeg 造一个 1 秒纯色视频,供 force 重跑真正走到抽帧/OCR。"""
    out = dirpath / "clip.mp4"
    subprocess.run(
        [
            settings.binary("ffmpeg"),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x120:d=1",
            "-r",
            "2",
            str(out),
        ],
        check=True,
        capture_output=True,
    )
    return out


def check_a6_skip_force() -> None:
    """已有 segments.json:不调引擎;force=True 才重新抽帧识别。"""
    work = _make_work()
    try:
        fake = _FakeEngine()
        pipeline.extract(
            pipeline.ExtractRequest(
                video=work / "missing.mp4", work=work, engine=fake, quiet=True
            )
        )
        check("A6 已有 segments.json 时不调用引擎", fake.calls == 0, str(fake.calls))
        check(
            "A6 跳过时沿用原 segments.json",
            "こんにちは、拓也です。" in (work / ".jpsub" / "segments.json").read_text(encoding="utf-8"),
        )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)

    tmp = Path(tempfile.mkdtemp(prefix="jpsub_pipeline_force_"))
    try:
        video = _tiny_video(tmp)
        work = tmp / "clip_sm99999"
        fake = _FakeEngine()
        pipeline.extract(
            pipeline.ExtractRequest(
                video=video,
                work=work,
                fps=2,
                crop="0.25",
                engine=fake,
                force=True,
                quiet=True,
            )
        )
        check("A6 force=True 时调用引擎", fake.calls > 0, str(fake.calls))
        check(
            "A6 force=True 产出 segments.json",
            (work / ".jpsub" / "segments.json").is_file(),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_a7_suite() -> None:
    mods = sorted(p for p in (ROOT / "jpsub").glob("*.py"))
    p = subprocess.run(
        [PY, "-m", "py_compile", *[str(m) for m in mods]],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    check(f"A7 py_compile {len(mods)} 个模块", p.returncode == 0, p.stderr[-400:])
    # 既有验收脚本不受本次重构影响(本脚本自身除外,避免递归)
    script = "verify_port_tools.py"
    q = subprocess.run(
        [PY, str(ROOT / "tests" / script)], capture_output=True, text=True, cwd=ROOT
    )
    tail = ((q.stdout or "").strip().splitlines() or [""])[-1]
    check(f"A7 {script} 通过", q.returncode == 0, tail)


def main() -> int:
    for fn in (
        check_a1_interface,
        check_a2_callers,
        check_a3_a4_golden,
        check_a5_commands,
        check_a6_skip_force,
        check_a7_suite,
    ):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(f"{fn.__name__} 未抛异常", False, f"{type(e).__name__}: {e}")
    print(f"\n通过 {_passed} 项,失败 {_failed} 项")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
