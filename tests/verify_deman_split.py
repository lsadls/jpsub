"""自动去人(deman)拆分验收:模块边界、导入隔离、数值等价、命令行行为。

用法:`.venv/bin/python tests/verify_deman_split.py`

数值 golden(`tests/fixtures/deman_golden/numeric.json`)是拆分**前**用
`jpsub.mask` 里的私有函数在同一批合成 RGB 帧上捕获的。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "deman_golden" / "numeric.json"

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


def _imports(rel: str) -> list[str]:
    """收集模块的 import 目标(相对导入记为 .x,绝对导入记全名)。"""
    import ast

    out: list[str] = []
    tree = ast.parse(src(rel))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (node.module or "")
            if node.module is None:  # from . import a, b —— 记成 .a/.b
                out.extend(prefix + a.name for a in node.names)
            else:
                out.extend(prefix for _ in node.names)
    return out


# ---- A1:模块边界 ----


def check_boundary() -> None:
    from jpsub import deman, masks

    check("A1 deman 公开 detect_masks", callable(getattr(deman, "detect_masks", None)))
    check(
        "A1 deman 公开 auto_masks_path",
        callable(getattr(deman, "auto_masks_path", None)),
    )

    mtext = src("jpsub/mask.py")
    for token in (
        "_SKIN_BLOCK",
        "_SKIN_MIN_AREA_FRAC",
        "_skin_mask",
        "_skin_regions",
        "_merge_tracks",
        "_sample_frames",
        "_rect_iou",
        "_union_rect",
        "_require_numpy",
        "def detect_masks",
        "def auto_masks_path",
    ):
        check(f"A1 mask.py 不再含 {token}", token not in mtext)
    # 依赖方向:mask(选取器)可以调用 deman(自动去人),但 deman 不得反向依赖 UI。
    # 单向即无环 —— picker-auto-detect 的「自动去人」按钮需要选取器直接触发检测。
    dimp = _imports("jpsub/deman.py")
    check(
        "A1 deman.py 不依赖 mask/webapp",
        not {"mask", ".mask", "webapp", ".webapp"} & set(dimp),
        str(dimp),
    )
    check(
        "A1 mask.py 单向依赖 deman",
        {"deman", ".deman"} & set(_imports("jpsub/mask.py")) != set(),
    )
    check("A1 mask.py 不再含 video_size 定义", "def video_size(" not in mtext)
    check("A1 mask.py 不再含 video_duration 定义", "def video_duration(" not in mtext)

    # masks.json 数据层独立,UI 与应用不再各自持有
    check("A1 masks.py 提供 MaskEntry", hasattr(masks, "MaskEntry"))
    for name in ("parse_masks", "save_masks", "default_masks_path"):
        check(f"A1 masks.py 提供 {name}", callable(getattr(masks, name, None)))
    check("A1 mask.py 从 masks 导入数据层", "from .masks import" in mtext)

    # ffprobe 帮助函数在 frames
    from jpsub import frames

    check("A1 frames 提供 video_size", callable(getattr(frames, "video_size", None)))
    check(
        "A1 frames 提供 video_duration",
        callable(getattr(frames, "video_duration", None)),
    )

    # 依赖方向:deman 不依赖 mask / webapp(按 AST 判,避免文档字符串误伤)
    dimports = _imports("jpsub/deman.py")
    check(
        "A1 deman 不 import mask",
        not any(m in ("mask", ".mask") for m in dimports),
        str(dimports),
    )
    check(
        "A1 deman 不 import webapp",
        not any(m.endswith("webapp") for m in dimports),
        str(dimports),
    )


# ---- A2:导入隔离 ----


def check_isolation() -> None:
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r});"
        "import jpsub.deman;"
        "print('numpy' in sys.modules, 'jpsub.webapp' in sys.modules,"
        "'jpsub.mask' in sys.modules, 'jpsub.masks' in sys.modules)"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    check(
        "A2 import jpsub.deman 不触发 numpy",
        r.stdout.split()[:1] == ["False"],
        r.stdout.strip(),
    )
    check(
        "A2 import jpsub.deman 不拉起 webapp",
        r.stdout.split()[1:2] == ["False"],
        r.stdout.strip(),
    )
    check(
        "A2 import jpsub.deman 不拉起打码 UI",
        r.stdout.split()[2:3] == ["False"],
        r.stdout.strip(),
    )

    # numpy 只在 detect_masks 入口校验:伪造缺失 numpy,断言 SystemExit 文案逐字不变
    code2 = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r}); sys.modules['numpy'] = None;"
        "from jpsub import deman;"
        "\ntry:\n deman._require_numpy()\n"
        "except SystemExit as e:\n print(str(e))"
    )
    r2 = subprocess.run([sys.executable, "-c", code2], capture_output=True, text=True)
    msg = r2.stdout.strip()
    # 只钉「说清缺的是 numpy 且给出装法」,不钉整句文案
    check(
        "A2 缺 numpy 报错点出依赖并给出装法",
        "numpy" in msg and "pip install" in msg and "jpsub[auto]" in msg,
        msg,
    )


# ---- A3:数值等价 ----


def check_numeric() -> None:
    import hashlib

    import numpy as np

    from jpsub import deman
    from jpsub.workdir import WorkDir

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))

    def frames() -> dict:
        h, w = 72, 128
        out = {}
        a = np.full((h, w, 3), 40, dtype=np.uint8)
        a[10:40, 20:60] = (200, 150, 130)
        out["skin_block"] = a
        b = np.full((h, w, 3), 30, dtype=np.uint8)
        b[30:60, 60:100] = (120, 85, 70)
        out["dark_skin"] = b
        out["neutral_gray"] = np.full((h, w, 3), 128, dtype=np.uint8)
        d = np.full((h, w, 3), 60, dtype=np.uint8)
        d[:, :] = (90, 60, 40)
        d[5:25, 5:25] = (190, 145, 125)
        d[40:65, 80:120] = (170, 120, 100)
        out["two_blocks"] = d
        rng = np.random.default_rng(1234)
        out["noise"] = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
        out["full_skin"] = np.full((h, w, 3), (205, 160, 140), dtype=np.uint8)
        # 非 8 整倍数尺寸与极小帧:覆盖块级连通的边界
        odd = np.full((33, 47, 3), 50, dtype=np.uint8)
        odd[5:20, 10:35] = (195, 150, 132)
        out["odd_47x33"] = odd
        tiny = np.full((8, 8, 3), 50, dtype=np.uint8)
        tiny[2:6, 2:6] = (200, 155, 135)
        out["tiny_8x8"] = tiny
        wide = np.full((9, 16, 3), 45, dtype=np.uint8)
        wide[1:8, 2:14] = (185, 140, 120)
        out["wide_16x9"] = wide
        return out

    got = {}
    for name, rgb in frames().items():
        skin = deman._skin_mask(rgb)
        got[name] = {
            "skin_true": int(skin.sum()),
            "skin_sha": hashlib.sha256(np.packbits(skin).tobytes()).hexdigest()[:16],
            "regions": [list(map(int, r)) for r in deman._skin_regions(rgb)],
        }
    check(
        "A3 肤色掩膜与区域逐项等于改动前",
        got == golden["frames"],
        str(
            {
                k: (v, golden["frames"].get(k))
                for k, v in got.items()
                if golden["frames"].get(k) != v
            }
        )[:400],
    )

    boxes, edges, prev = [], [], []
    for sec in range(3):
        boxes.append((sec, (20, 10, 40, 30)))
        cur = [len(boxes) - 1]
        for j in prev:
            edges.append((cur[0], j))
        prev = cur
    boxes.append((3, (90, 40, 20, 20)))
    merged = [
        {
            "start": e.start,
            "end": e.end,
            "x": e.x,
            "y": e.y,
            "w": e.w,
            "h": e.h,
            "effect": e.effect,
        }
        for e in deman._merge_tracks(boxes, edges, 1.0, (128, 72))
    ]
    check("A3 跟踪合并结果等于改动前", merged == golden["merge"], str(merged)[:300])

    # 落盘位置:masks.auto.json 与 masks.json 同目录不同名
    tmp = Path(harness.scratch(prefix="demanpath-"))
    try:
        video = tmp / "条目" / "条目.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"")
        auto = deman.auto_masks_path(video)
        default = WorkDir.of(video).masks
        check(
            "A3 masks.auto.json 与 masks.json 同目录",
            auto.parent == default.parent,
            str(auto),
        )
        check(
            "A3 masks.auto.json 文件名不变", auto.name == "masks.auto.json", auto.name
        )
        check(
            "A3 masks.auto.json 在 .jpsub 下",
            auto.parent.name == ".jpsub",
            str(auto.parent),
        )
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


# ---- A4:命令行行为不变 ----


def check_cli() -> None:
    from jpsub import cli

    args = cli.parse_args(["mask", "x.mp4", "--auto"])
    check("A4 --auto 仍被解析", getattr(args, "auto", None) is True)
    args = cli.parse_args(["mask", "x.mp4"])
    check("A4 无 --auto 时仍是手工选取器", getattr(args, "auto", None) is False)

    ctext = src("jpsub/cli.py")
    check("A4 cli 的 --auto 从 deman 取 detect_masks", "from .deman import" in ctext)
    check(
        "A4 cli 不再从 mask 取 detect_masks",
        "from .mask import auto_masks_path" not in ctext,
    )

    # maskapply 仍走 mask.apply_masks + masks.default_masks_path
    mtext = src("jpsub/mask.py")
    check("A4 apply_masks 仍在 mask.py", "def apply_masks(" in mtext)
    check(
        "A4 default_masks_path 在 masks.py",
        "def default_masks_path(" in src("jpsub/masks.py"),
    )

    _check_cli_auto_run()


def _check_cli_auto_run() -> None:
    """真跑 `mask --auto`:落盘位置、条目内容、缺 numpy 的退出文案。"""
    import shutil

    tmp = Path(harness.scratch(prefix="demancli-"))
    try:
        video = tmp / "条目" / "条目.mp4"
        video.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "tests" / "fixtures" / "media" / "deman.mp4", video)
        out = tmp / "masks.auto.json"
        # 干净环境跑子进程:但 HOME 要留着(Path.home() 之类会用到),指到临时目录
        env = {
            **os.environ,
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp),
            "PYTHONPATH": str(ROOT),
        }
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "jpsub.cli",
                "mask",
                str(video),
                "--auto",
                "--masks",
                str(out),
            ],
            capture_output=True,
            text=True,
            cwd=str(tmp),
            env=env,
        )
        check(
            "A4 真跑 mask --auto 退出码 0",
            r.returncode == 0,
            (r.stderr or r.stdout)[-300:],
        )
        check("A4 --masks 指定的落盘位置生效", out.exists(), str(out))
        if out.exists():
            items = json.loads(out.read_text(encoding="utf-8"))
            check(
                "A4 落盘条目字段与改动前一致",
                all(
                    set(i) == {"start", "end", "x", "y", "w", "h", "effect", "vol"}
                    for i in items
                )
                and bool(items),
                str(items)[:200],
            )
            check(
                "A4 效果固定 color:000000",
                all(i["effect"] == "color:000000" for i in items),
                str(items)[:200],
            )
        # 输出必须报出与落盘一致的检出条数与落盘路径(措辞不钉)
        if out.exists():
            n = len(json.loads(out.read_text(encoding="utf-8")))
            check(
                "A4 输出报出检出条数与落盘路径",
                re.search(rf"(?<!\d){n}(?!\d)", r.stdout) is not None
                and str(out) in r.stdout,
                r.stdout[-200:],
            )

        # 缺 numpy:同一命令在 sys.modules['numpy']=None 下必须给出安装提示并非零退出
        sitecustomize = tmp / "sitecustomize.py"
        sitecustomize.write_text(
            "import sys; sys.modules['numpy'] = None\n", encoding="utf-8"
        )
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "jpsub.cli",
                "mask",
                str(video),
                "--auto",
                "--masks",
                str(out),
            ],
            capture_output=True,
            text=True,
            cwd=str(tmp),
            env={
                **os.environ,
                "PATH": "/usr/bin:/bin",
                "HOME": str(tmp),
                "PYTHONPATH": f"{tmp}:{ROOT}",
            },
        )
        msg2 = r.stdout + r.stderr
        check("A4 缺 numpy 时非零退出", r.returncode != 0, str(r.returncode))
        check(
            "A4 缺 numpy 的 CLI 报错点出依赖并给出装法",
            "numpy" in msg2 and "pip install" in msg2 and "jpsub[auto]" in msg2,
            msg2[-300:],
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A5:文档 ----


def check_docs() -> None:
    md = src("archive/mask.md")
    check("A5 archive/mask.md 指明实现位置", "jpsub/deman.py" in md)
    check("A5 CHANGELOG 记录 deman 拆分", "deman.py" in src("CHANGELOG.md"))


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
    check(
        "A6 verify_port_tools.py 由 precommit 映射驱动",
        (ROOT / "tests" / "verify_port_tools.py").is_file()
        and bool(harness.triggers("verify_port_tools.py")),
        "脚本不存在或映射缺失",
    )


def main() -> int:
    only = None
    argv = sys.argv[1:]
    if "--only" in argv:
        only = argv[argv.index("--only") + 1]
    groups = {
        "boundary": [check_boundary],
        "isolation": [check_isolation],
        "numeric": [check_numeric],
        "cli": [check_cli],
        "docs": [check_docs],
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
