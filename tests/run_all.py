"""全量整跑验收脚本,并报出每个脚本的耗时。

用法: ``.venv/bin/python tests/run_all.py``;全部通过时退出码 0。
这是唯一的整跑入口:各 verify_*.py 不再互相嵌套调用(同一脚本会被跑好几遍)。
临时目录也由这里统一管辖:子进程的 TMPDIR 指到本次跑批的目录,退出时整棵删掉,
脚本自己漏删临时目录也不会攒垃圾。
不跑 tests/smoke_upload_cli.py:端到端 smoke(起子进程走 CLI 入口),按 AGENTS
在改投稿代码时手动跑(进程内已三重隔离,不会真实投稿)。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
PY = sys.executable

sys.path.insert(0, str(TESTS))
import harness

SKIP = "tests/smoke_upload_cli.py"  # 端到端 smoke(子进程),按 AGENTS 手动跑


def main() -> int:
    scratch = Path(tempfile.mkdtemp(prefix="jpsub_tests_"))
    # 同时隔离 HOME:子脚本写 $HOME 不得动用户真实家目录。
    # uv 缓存例外:隔离 HOME 后 uv 找不到构建后端缓存,verify_webapi 的
    # `uv build` 每次重下 setuptools(42s~73s);把缓存目录指回真实用户缓存(0.9s)。
    home = scratch / "home"
    home.mkdir()
    env = dict(
        os.environ,
        TMPDIR=str(scratch),
        HOME=str(home),
        UV_CACHE_DIR=os.environ.get("UV_CACHE_DIR")
        or str(Path.home() / ".cache" / "uv"),
    )
    rows: list[tuple[str, float, int]] = []
    try:
        for p in sorted(TESTS.glob("verify_*.py")):
            dep = harness.optional_dep_missing(p.name)
            if dep:
                print(f"[skip] {p.name}:没装可选依赖 {dep}(AGENTS:不算回归)")
                continue
            t0 = time.monotonic()
            r = subprocess.run(
                [PY, str(p)], cwd=ROOT, env=env, capture_output=True, text=True
            )
            dt = time.monotonic() - t0
            rows.append((p.name, dt, r.returncode))
            print(f"[{'ok  ' if r.returncode == 0 else 'FAIL'}] {dt:6.1f}s {p.name}")
            if r.returncode != 0:
                tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
                for line in tail[-12:]:
                    print(f"       {line}")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    total = sum(dt for _, dt, _ in rows)
    failed = [name for name, _, rc in rows if rc]
    print(
        f"\n{len(rows)} 个脚本,通过 {len(rows) - len(failed)},"
        f"失败 {len(failed)},共 {total:.1f}s"
    )
    print(f"未跑:{SKIP}(端到端 smoke,按 AGENTS 手动跑)")
    if failed:
        print("  失败:" + "、".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
