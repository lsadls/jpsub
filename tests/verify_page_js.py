"""三个网页的页面脚本验收:内联 JS 必须能解析,占位符必须都被替换。

页面是整段 ``<script>``,任何一处写错都会让**整页**脚本失效——按钮不响应、
列表空白,而后端一切正常,排查时极易误判成数据问题(2026-10-10 主页就因此
空白过一次:JS 的 ``'\\n'`` 被写成 Python 转义,渲染成真实换行,字符串未闭合)。

本脚本覆盖两类失效:

1. **源级**:``_PAGE`` 模板的 ``<script>`` 区域里不允许出现 Python 的 ``\\n`` /
   ``\\t`` 转义——想写 JS 的 ``\\n`` 必须写 ``\\\\n``。这条不需要 node,抓的是
   「转义写错」这个根因,而不是它恰好造成的语法错误。
2. **渲染级**:真起三个页面的服务,取 ``GET /`` 的 HTML,抽出内联脚本交给
   ``node --check``;同时断言没有未替换的 ``@@X@@`` 占位符。

用法:``.venv/bin/python tests/verify_page_js.py [--only source|rendered]``
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GOLDEN = ROOT / "tests" / "fixtures" / "webapp_golden"

PASSES = 0
FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASSES
    if cond:
        PASSES += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def pages() -> dict[str, str]:
    """三个页面模板(占位符未替换)。"""
    from jpsub import edit as edit_mod
    from jpsub import home as home_mod
    from jpsub import mask as mask_mod

    return {"home": home_mod._PAGE, "edit": edit_mod._PAGE, "mask": mask_mod._PAGE}


def scripts_of(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.DOTALL)


# ---------------------------------------------------------------- 源级检查


def check_source_escapes() -> None:
    """``<script>`` 区域里不许有 Python 的 \\n / \\t 转义(必须写成 \\\\n / \\\\t)。"""
    for name, src in pages().items():
        body = "".join(scripts_of(src))
        check(f"source {name} 有内联脚本", bool(body))
        # 模板里的真实换行来自源码换行,正常;这里只找「转义字符」——
        # Python 已把 \t 变成控制字符,所以直接数控制字符本身。
        bad_t = body.count("\t")
        bad_f = body.count("\f") + body.count("\v")
        check(f"source {name} 脚本区域无制表符转义", bad_t == 0, f"发现 {bad_t} 个真实制表符")
        check(f"source {name} 脚本区域无 \\f/\\v 转义", bad_f == 0, f"发现 {bad_f} 个")
        # 未闭合的字符串:同一行内引号数量为奇数的行(近似判据,精确判据交给 node)
        odd = [
            ln for ln in body.split("\n")
            if ln.count("'") % 2 and "//" not in ln and not ln.rstrip().endswith("\\")
        ]
        check(f"source {name} 无单引号未闭合行", not odd, f"{odd[:2]}")


def check_source_placeholders() -> None:
    """模板里用到的占位符必须都在 ``render_page`` 的替换表里。"""
    from jpsub import edit as edit_mod
    from jpsub import home as home_mod
    from jpsub import mask as mask_mod

    for name, mod in (("home", home_mod), ("edit", edit_mod), ("mask", mask_mod)):
        src = mod._PAGE
        used = set(re.findall(r"@@([A-Z_]+)@@", src))
        # 渲染函数里出现的 @@X@@ 键
        text = (ROOT / "jpsub" / f"{name}.py").read_text(encoding="utf-8")
        provided = set(re.findall(r'"@@([A-Z_]+)@@"', text))
        missing = used - provided
        check(f"source {name} 占位符都有替换值", not missing, str(sorted(missing)))


# ---------------------------------------------------------------- 渲染级检查


def build_home(tmp: Path):
    from jpsub import home as home_mod

    root = tmp / "out"
    root.mkdir(parents=True, exist_ok=True)
    return home_mod._Home(root)


def build_mask(tmp: Path):
    from jpsub import mask as mask_mod
    from jpsub import workdir

    video = tmp / "clip.mp4"
    shutil.copyfile(GOLDEN / "mask" / "clip.mp4", video)
    masks = tmp / "maskwork" / ".jpsub" / "masks.json"
    masks.parent.mkdir(parents=True, exist_ok=True)
    return mask_mod._Picker(video, masks, workdir.WorkDir.at(masks.parent.parent))


def build_edit(tmp: Path):
    from jpsub import edit as edit_mod

    work = tmp / "golden_case_sm99999"
    (work / ".jpsub").mkdir(parents=True, exist_ok=True)
    fixture = ROOT / "tests" / "fixtures" / "pipeline_golden"
    for f in ("segments.json", "cache.json", "style.json"):
        (work / ".jpsub" / f).write_bytes((fixture / f).read_bytes())
    (work / "info.txt").write_text(
        (fixture / "info.txt").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return edit_mod._Editor(work)


BUILDERS = {"home": build_home, "mask": build_mask, "edit": build_edit}


def srv_of(tool):
    app = getattr(tool, "app", None)
    return app.srv if app is not None else tool.srv


def fetch_page(tool) -> str:
    srv = srv_of(tool)
    addr = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(addr + "/", timeout=20) as r:
            return r.read().decode("utf-8")
    finally:
        srv.shutdown()
        srv.server_close()


def check_rendered() -> None:
    node = shutil.which("node")
    if not node:
        print("[skip] 无 node,跳过渲染后的 JS 语法检查")
        return
    import subprocess

    for name, build in BUILDERS.items():
        tmp = Path(tempfile.mkdtemp(prefix=f"pagejs-{name}-"))
        try:
            html = fetch_page(build(tmp))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        check(f"rendered {name} 无未替换占位符", "@@" not in html,
              str(sorted(set(re.findall(r"@@[A-Z_]+@@", html)))))
        scripts = scripts_of(html)
        check(f"rendered {name} 有内联脚本", bool(scripts))
        for i, js in enumerate(scripts):
            fp = Path(tempfile.mkdtemp(prefix="pagejs-src-")) / f"{name}{i}.js"
            fp.write_text(js, encoding="utf-8")
            r = subprocess.run([node, "--check", str(fp)], capture_output=True, text=True, check=False)
            detail = r.stderr.strip().splitlines()
            check(f"rendered {name}#{i} 语法正确", r.returncode == 0,
                  detail[1].strip() if len(detail) > 1 else r.stderr.strip()[:200])
            shutil.rmtree(fp.parent, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["source", "rendered"])
    args = ap.parse_args()
    if not args.only or args.only == "source":
        check_source_escapes()
        check_source_placeholders()
    if not args.only or args.only == "rendered":
        check_rendered()
    print(f"\n通过 {PASSES} 项,失败 {len(FAILS)} 项")
    if FAILS:
        print("  失败:" + "、".join(FAILS))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
