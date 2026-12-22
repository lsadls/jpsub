"""验收脚本共享助手:临时目录(进程退出即清)与 precommit 映射查询。

临时目录:``scratch()`` 是 ``tempfile.mkdtemp`` 的替身,登记过的目录在进程退出时
(哪怕脚本中途报错)整棵删掉,单跑某个 verify 脚本也不在系统临时目录留垃圾。

映射查询:各 verify_*.py 不再互相嵌套跑别的脚本(同一脚本会被跑好几遍、整跑变慢),
"这些脚本确实会被跑到"由 ``tools/precommit.py`` 的映射与 ``tests/run_all.py`` 承担,
脚本里只静态断言自己在映射里。
"""

from __future__ import annotations

import ast
import atexit
import importlib.util
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRE_COMMIT = ROOT / "tools" / "precommit.py"
_SCRATCH: list[str] = []


def scratch(prefix: str = "jpsub_test_") -> str:
    """建临时目录并登记清理(返回值与 ``tempfile.mkdtemp`` 一致,是 str)。"""
    p = tempfile.mkdtemp(prefix=prefix)
    _SCRATCH.append(p)
    return p


@atexit.register
def _cleanup() -> None:
    for p in _SCRATCH:
        shutil.rmtree(p, ignore_errors=True)


_CONSTS: dict[str, object] | None = None
_CONST_NAMES = ("MODULE_TESTS", "FALLBACK_TESTS", "OPTIONAL_DEPS")


def _precommit_consts() -> dict[str, object]:
    """从 tools/precommit.py 读出映射常量。

    只解析不执行:``exec_module`` 会把整个脚本(含它的 import 与顶层副作用)跑一遍,
    为了两个常量把提交钩子的逻辑拉进测试进程并不划算。"""
    global _CONSTS
    if _CONSTS is None:
        tree = ast.parse(PRE_COMMIT.read_text(encoding="utf-8"))
        out: dict[str, object] = {}
        for node in tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                name, value = node.target.id, node.value
            elif (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                name, value = node.targets[0].id, node.value
            else:
                continue
            if name in _CONST_NAMES and value is not None:
                out[name] = ast.literal_eval(value)
        _CONSTS = out
    return _CONSTS


def triggers(script: str) -> list[str]:
    """会触发该脚本的映射模式(空 = 改对应模块时没人跑它)。"""
    consts = _precommit_consts()
    name = script if script.endswith(".py") else f"{script}.py"
    out = [pat for pat, tests in consts["MODULE_TESTS"] if name in tests]
    if name in consts["FALLBACK_TESTS"]:
        out.append("jpsub/*.py 兜底")
    return out


def optional_dep_missing(script: str) -> str | None:
    """脚本声明的可选依赖缺失时返回依赖名,否则 None(precommit 同样跳过)。"""
    dep = _precommit_consts()["OPTIONAL_DEPS"].get(script)
    if dep is None or importlib.util.find_spec(dep) is not None:
        return None
    return dep
