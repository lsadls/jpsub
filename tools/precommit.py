#!/usr/bin/env python3
"""提交前闸门：暂存文件 → ruff 定点修复 + 只跑相关验收脚本。

由 `.githooks/pre-commit` 调用（启用：`git config core.hooksPath .githooks`）。

规则
- 风格只碰暂存文件：`ruff format` + `ruff check --fix`（安全修复），修完重新 `git add`；
  修不干净的报错拦住提交，不替用户猜语义。
- 测试按 MODULE_TESTS 把改动文件映射到脚本，只跑命中的；一个文件命中多条规则就并集。
  未映射的 `jpsub/*.py` 回退到 `tests/verify_pipeline.py`（最广的那个），宁可慢也别漏。
- 暂存的验收脚本自己就是测试：`tests/verify_x.py` 直接跑 `tests/verify_x.py`。
- 全量整跑用 `tests/run_all.py`（逐脚本计时）；验收脚本之间不互相嵌套跑，
  只静态断言自己在下面的映射里。
- 不跑 `tests/smoke_upload_cli.py`：端到端 smoke（起子进程走 CLI 入口），按 AGENTS.md
  手动跑；其子进程内已三重隔离，不会真实投稿。
- 脚本声明的可选依赖缺失时（`OPTIONAL_DEPS`）跳过并说明，不当失败——
  与 AGENTS.md「numpy 没装不算回归」一致。
- 绕过：`git commit --no-verify`；只想跳过测试可 `JPSUB_SKIP_TESTS=1`。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
TESTS = "tests"

# (glob, 要跑的验收脚本)。按顺序匹配，同一文件可命中多条。
MODULE_TESTS: list[tuple[str, tuple[str, ...]]] = [
    ("jpsub/web/*", ("verify_page_js.py",)),
    ("jpsub/webassets.py", ("verify_page_js.py", "verify_webapi.py")),
    (
        "jpsub/webapp.py",
        ("verify_webapp.py", "verify_webapi.py", "verify_gui_hardening.py"),
    ),
    ("jpsub/home.py", ("verify_home_timeline.py", "verify_webapp.py")),
    ("jpsub/edit.py", ("verify_webapp.py",)),
    ("jpsub/mask.py", ("verify_gui_hardening.py",)),
    ("jpsub/masks.py", ("verify_gui_hardening.py",)),
    ("jpsub/frames.py", ("verify_gui_hardening.py",)),
    ("jpsub/deman.py", ("verify_deman_split.py",)),
    ("jpsub/workdir.py", ("verify_workdir.py",)),
    ("jpsub/handoff.py", ("verify_workdir.py",)),
    # subtitle/ai/cache/segment 由 port-karou-tools 验收逐条对拍,整跑时也在
    # tests/run_all.py 里,这里补上映射免得改了只剩最广的兜底。
    ("jpsub/segment.py", ("verify_workdir.py", "verify_port_tools.py")),
    ("jpsub/subtitle.py", ("verify_port_tools.py",)),
    ("jpsub/ai.py", ("verify_port_tools.py",)),
    ("jpsub/cache.py", ("verify_port_tools.py", "verify_pipeline.py")),
    ("jpsub/trigger.py", ("verify_trigger.py",)),
    ("jpsub/vision.py", ("verify_vision.py",)),
    ("jpsub/aiassist.py", ("verify_vision.py",)),
    ("jpsub/voice.py", ("verify_voice.py",)),
    ("jpsub/pipeline.py", ("verify_pipeline.py", "verify_voice.py")),
    ("jpsub/sensitive.py", ("verify_sensitive_words.py",)),
    ("jpsub/progress.py", ("verify_logs.py",)),
    ("jpsub/utils.py", ("verify_logs.py",)),
    (
        "jpsub/bili.py",
        (
            "verify_bili_vendor.py",
            "verify_bili_parity.py",
            "verify_upload_local.py",
        ),
    ),
    ("jpsub/bili_login.py", ("verify_upload_local.py",)),
    ("jpsub/upload.py", ("verify_upload_local.py",)),
    ("tools/sync_biliup.py", ("verify_bili_vendor.py", "verify_bili_parity.py")),
    ("docs/*", ("verify_docs.py",)),
    ("AGENTS.md", ("verify_docs.py",)),
    ("CHANGELOG.md", ("verify_docs.py",)),
    ("README.md", ("verify_docs.py",)),
]

# 没被上面任何规则覆盖的 jpsub 模块：跑最广的验收，宁可慢也不放过。
FALLBACK_TESTS: tuple[str, ...] = ("verify_pipeline.py",)

# 脚本 → 缺了就不跑的可选依赖（AGENTS.md：numpy 属 jpsub[auto]，没装不算回归）。
OPTIONAL_DEPS: dict[str, str] = {"verify_deman_split.py": "numpy"}

RUFF = ROOT / ".venv" / "bin" / "ruff"


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"[pre-commit] git {' '.join(args)} 失败：{out.stderr.strip()}")
    return out.stdout


def staged_paths() -> list[str]:
    out = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [p for p in out.split("\0") if p]


def match_tests(files: list[str]) -> list[str]:
    picked: list[str] = []
    for f in files:
        if f.startswith(f"{TESTS}/verify_") or f == f"{TESTS}/smoke_upload_cli.py":
            if f.endswith(".py"):
                picked.append(f)
            continue
        hit = False
        for pattern, tests in MODULE_TESTS:
            if Path(f).match(pattern):
                picked += [f"{TESTS}/{t}" for t in tests]
                hit = True
        if not hit and f.startswith("jpsub/") and f.endswith(".py"):
            picked += [f"{TESTS}/{t}" for t in FALLBACK_TESTS]
    seen: set[str] = set()
    return [p for p in picked if not (p in seen or seen.add(p))]


def run_ruff(files: list[str]) -> None:
    py = [f for f in files if f.endswith(".py") and (ROOT / f).exists()]
    if not py:
        return
    if not RUFF.exists():
        sys.exit(f"[pre-commit] 找不到 {RUFF}，先跑 `uv sync`（ruff 在 dev 依赖里）")
    print(f"[pre-commit] ruff：{len(py)} 个暂存 Python 文件")
    # --force-exclude：显式给出的路径也走 pyproject 的 exclude（jpsub/bili.py 是 vendored
    # 上游裁剪，AST 要与 fixture 逐字一致，连自动修复都不能碰）。
    fmt = subprocess.run([str(RUFF), "format", "--force-exclude", *py], cwd=ROOT)
    if fmt.returncode != 0:
        sys.exit("[pre-commit] ruff format 失败，见上方输出")
    subprocess.run(
        [
            str(RUFF),
            "check",
            "--force-exclude",
            "--fix",
            "--output-format",
            "concise",
            *py,
        ],
        cwd=ROOT,
    )
    # 再查一遍：自动修不掉的（要人判断语义）直接拦住，并把已修好的内容放回暂存区
    final = subprocess.run(
        [str(RUFF), "check", "--force-exclude", "--output-format", "concise", *py],
        cwd=ROOT,
    )
    if final.returncode != 0:
        sys.exit(
            "[pre-commit] 以上 ruff 问题需要手工处理（自动修复已应用，可重新 git add）"
        )
    subprocess.run(["git", "add", "--", *py], cwd=ROOT, check=True)


def dep_missing(mod: str) -> bool:
    return (
        subprocess.run([str(PY), "-c", f"import {mod}"], capture_output=True).returncode
        != 0
    )


def run_tests(scripts: list[str]) -> None:
    failed: list[str] = []
    for script in scripts:
        name = Path(script).name
        mod = OPTIONAL_DEPS.get(name)
        if mod and dep_missing(mod):
            print(f"[pre-commit] 跳过 {name}：没装可选依赖 {mod}")
            continue
        print(f"[pre-commit] 跑 {script}")
        if subprocess.run([str(PY), script], cwd=ROOT).returncode != 0:
            failed.append(script)
    if failed:
        sys.exit("[pre-commit] 验收未通过：" + "、".join(failed))


def main() -> None:
    if not PY.exists():
        sys.exit(f"[pre-commit] 找不到 {PY}，按 AGENTS.md 用仓库 .venv 跑")
    files = staged_paths()
    run_ruff(files)
    if os.environ.get("JPSUB_SKIP_TESTS"):
        print("[pre-commit] JPSUB_SKIP_TESTS=1，跳过验收脚本")
        return
    scripts = match_tests(files)
    if not scripts:
        print("[pre-commit] 没有相关验收脚本，跳过")
        return
    run_tests(scripts)
    print(f"[pre-commit] ok（{len(scripts)} 个验收脚本）")


if __name__ == "__main__":
    main()
