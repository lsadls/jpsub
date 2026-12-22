"""验收脚本共享助手:临时目录(进程退出即清)与 precommit 映射查询。

临时目录:``scratch()`` 是 ``tempfile.mkdtemp`` 的替身,登记过的目录在进程退出时
(哪怕脚本中途报错)整棵删掉,单跑某个 verify 脚本也不在系统临时目录留垃圾。

映射查询:各 verify_*.py 不再互相嵌套跑别的脚本(同一脚本会被跑好几遍、整跑变慢),
"这些脚本确实会被跑到"由 ``tools/precommit.py`` 的映射与 ``tests/run_all.py`` 承担,
脚本里只静态断言自己在映射里。
"""

from __future__ import annotations

import atexit
import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRE_COMMIT = ROOT / "tools" / "precommit.py"
_MOD_NAME = "jpsub_precommit_map"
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


def _precommit():
    """导入 tools/precommit.py 只为取映射常量:模块里只有常量与函数定义。"""
    if _MOD_NAME in sys.modules:
        return sys.modules[_MOD_NAME]
    spec = importlib.util.spec_from_file_location(_MOD_NAME, PRE_COMMIT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sys.modules[_MOD_NAME] = mod
    return mod


def triggers(script: str) -> list[str]:
    """会触发该脚本的映射模式(空 = 改对应模块时没人跑它)。"""
    mod = _precommit()
    name = script if script.endswith(".py") else f"{script}.py"
    out = [pat for pat, tests in mod.MODULE_TESTS if name in tests]
    if name in mod.FALLBACK_TESTS:
        out.append("jpsub/*.py 兜底")
    return out


def optional_dep_missing(script: str) -> str | None:
    """脚本声明的可选依赖缺失时返回依赖名,否则 None(precommit 同样跳过)。"""
    mod = _precommit()
    dep = mod.OPTIONAL_DEPS.get(script)
    if dep is None or importlib.util.find_spec(dep) is not None:
        return None
    return dep
