"""验收检查:本地网页工具骨架(webapp)与三个工具的 HTTP 行为等价。

用法:``.venv/bin/python tests/verify_webapp.py [--only home|mask|edit]``;全部通过时退出码 0。
``--only`` 只跑指定工具的 HTTP 比对(改单个工具时用),源码检查始终执行。

覆盖 brief 的 A1-A5:
- A1 骨架接口 + 三个工具不再有 self.path 比较链、不再有函数内 import urllib.parse;
- A2 挑端口/开浏览器/serve_forever/空闲退出只在 webapp.py 中;
- A3 三工具关键端点的状态码与响应体与改动前 golden 一致;
- A4 页面关键标记仍在,空闲退出仍在无请求超阈值后关闭服务;
- A5 主页 spawn/launch 两条任务路径与状态板 JSON 不变。
A6(跑其余验收脚本 + py_compile)由协调者在集成阶段执行。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GOLDEN = ROOT / "tests" / "fixtures" / "webapp_golden"
FAILS: list[str] = []
PASSES = 0


def ok(name: str, detail: str = "") -> None:
    global PASSES
    PASSES += 1
    print(f"[ok  ] {name}{(': ' + detail) if detail else ''}")


def fail(name: str, detail: str) -> None:
    FAILS.append(name)
    print(f"[FAIL] {name}: {detail}")


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        ok(name)
    else:
        fail(name, detail or "条件不成立")


# ---------------------------------------------------------------- 源码检查


def src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def check_sources() -> None:
    """A1/A2:骨架接口存在,三个工具里不再有旧的重复实现。"""
    import jpsub.webapp as webapp

    for sym in ("App", "Route", "Request", "serve", "render_page", "IdleQuit"):
        check(f"A1 webapp 公开 {sym}", hasattr(webapp, sym))

    tools = {"home": "jpsub/home.py", "mask": "jpsub/mask.py", "edit": "jpsub/edit.py"}
    for name, rel in tools.items():
        text = src(rel)
        check(f"A1 {name} 无 self.path 比较链",
              "self.path ==" not in text and "self.path.startswith(" not in text,
              "仍存在 self.path 比较")
        in_func_parse = "\n                    import urllib.parse" in text or (
            "    import urllib.parse" in text
        )
        check(f"A1 {name} 无函数内 import urllib.parse", not in_func_parse,
              "仍有函数内 import urllib.parse")
        for sym in ("pick_server", "open_browser", "serve_forever", "IdleQuit"):
            check(f"A2 {name} 不再出现 {sym}", sym not in text, f"{rel} 仍引用 {sym}")

    wtext = src("jpsub/webapp.py")
    for sym, why in (
        ("ThreadingHTTPServer(", "挑端口/建服务"),
        ("webbrowser.open(", "开浏览器"),
        ("serve_forever(", "跑服务"),
        ("class IdleQuit", "空闲退出"),
    ):
        check(f"A2 骨架负责{why}", sym in wtext)


def check_import_isolation() -> None:
    """A1:导入骨架不引入具体工具模块。"""
    import subprocess

    code = (
        "import sys, jpsub.webapp\n"
        "bad=[m for m in ('jpsub.home','jpsub.mask','jpsub.edit','jpsub.cli') if m in sys.modules]\n"
        "print(','.join(bad))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True
    )
    check("A1 import jpsub.webapp 不引入工具模块", out.returncode == 0 and not out.stdout.strip(),
          out.stdout.strip() or out.stderr.strip()[-200:])


# ---------------------------------------------------------------- HTTP 比对


def fetch(addr: str, path: str, method: str = "GET") -> tuple[int, str, bytes]:
    req = urllib.request.Request(addr + path, data=None if method == "GET" else b"{}",
                                method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def compare_endpoints(name: str, addr: str, endpoints: list) -> None:
    golden = json.loads((GOLDEN / name / "responses.json").read_text(encoding="utf-8"))
    for want, (method, path) in zip(golden["endpoints"], endpoints, strict=True):
        status, ctype, data = fetch(addr, path, method)
        label = f"A3 {name} {method} {path}"
        if (method, path) != (want["method"], want["path"]):
            fail(label, f"golden 顺序不匹配:{want['method']} {want['path']}")
            continue
        if status != want["status"]:
            fail(label, f"状态码 {status} != {want['status']}")
            continue
        if ctype != want["ctype"]:
            fail(label, f"Content-Type {ctype!r} != {want['ctype']!r}")
            continue
        if want["body"] is None:
            got = [len(data), hashlib.sha256(data).hexdigest()]
            check(label, got == want["sha_len"], f"响应体 {got} != {want['sha_len']}")
        else:
            check(label, data.decode("utf-8", "replace") == want["body"], "响应体不同")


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


TOOLS = {
    "home": (build_home, [("GET", "/"), ("GET", "/ping"), ("GET", "/list"),
                          ("GET", "/jobs"), ("GET", "/presets"), ("GET", "/usage"),
                          ("GET", "/crop-meta?name=nope"),
                          ("GET", "/crop-frame?name=nope"),
                          ("GET", "/info?name=nope"), ("GET", "/tags?name=nope"),
                          ("GET", "/upload-meta?name=nope"),
                          ("GET", "/glossary-candidates?name=nope"),
                          ("GET", "/glossary?scope=global&name="),
                          ("GET", "/upload-video?name=a.txt"),
                          ("POST", "/page-close"), ("POST", "/kill"), ("POST", "/del"),
                          ("GET", "/no-such-endpoint")]),
    "mask": (build_mask, [("GET", "/"), ("GET", "/exists"), ("GET", "/backups"),
                          ("GET", "/apply-status"), ("GET", "/video"),
                          ("GET", "/no-such-endpoint")]),
    "edit": (build_edit, [("GET", "/"), ("GET", "/ping"), ("GET", "/trstatus"),
                          ("GET", "/backups"), ("GET", "/no-such-endpoint")]),
}


def srv_of(tool):
    app = getattr(tool, "app", None)
    return app.srv if app is not None else tool.srv


MARKERS = {
    "mask": ("<title>", "<video", "<script"),
    "edit": ("<title>", "<video", "<script"),
    "home": ("<title>", "<script"),
}


def check_http(names: list[str]) -> None:
    for name in names:
        build, endpoints = TOOLS[name]
        tmp = Path(tempfile.mkdtemp(prefix=f"webapp-{name}-"))
        tool = build(tmp)
        srv = srv_of(tool)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            compare_endpoints(name, addr, endpoints)
            status, _, data = fetch(addr, "/")
            html = data.decode("utf-8", "replace")
            missing = [m for m in MARKERS[name] if m not in html]
            check(f"A4 {name} 页面关键标记", status == 200 and not missing, f"缺少 {missing}")
        finally:
            srv.shutdown()
            srv.server_close()
            shutil.rmtree(tmp, ignore_errors=True)


def check_idle_quit() -> None:
    """A4:页面关闭 beacon(/quit)后无新请求才关闭服务;期间有请求则继续服务。"""
    from jpsub import edit as edit_mod

    tmp = Path(tempfile.mkdtemp(prefix="webapp-idle-"))
    try:
        tool = build_edit(tmp)
        srv = srv_of(tool)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        timeout = getattr(tool.idle, "timeout", 1.5)

        port = srv.server_address[1]

        def alive() -> bool:
            """纯 TCP 探活:不产生 HTTP 请求,因此不会刷新空闲计时。"""
            import socket

            with socket.socket() as sock:
                sock.settimeout(0.5)
                return sock.connect_ex(("127.0.0.1", port)) == 0

        # 发 /quit 后继续轮询:请求续期,服务不关
        fetch(addr, "/quit", "POST")
        for _ in range(10):
            time.sleep(0.3)
            fetch(addr, "/ping")
        check("A4 /quit 后仍有请求时不关闭", alive())
        check("A4 有请求时 /ping 仍可用", fetch(addr, "/ping")[0] == 200)

        # 再发 /quit 后保持静默:超过阈值后关闭
        fetch(addr, "/quit", "POST")
        deadline = time.time() + timeout * 4 + 4
        while time.time() < deadline and alive():
            time.sleep(0.2)
        check("A4 /quit 后无请求则关闭服务", not alive(), "服务仍在运行")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_request_semantics() -> None:
    """A3 补充:精确端点不接受 query 串;非法 JSON 仍回 {"ok": false}。"""
    from jpsub import edit as edit_mod

    tmp = Path(tempfile.mkdtemp(prefix="webapp-sem-"))
    try:
        tool = build_edit(tmp)
        srv = srv_of(tool)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        status, _, _ = fetch(addr, "/ping?x=1")
        check("A3 精确端点带 query 仍 404", status == 404, f"状态码 {status}")
        req = urllib.request.Request(addr + "/style", data=b"not-json", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        check("A3 非法 JSON 回 ok:false", body.get("ok") is False, str(body)[:80])
        req = urllib.request.Request(addr + "/style", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            empty = json.loads(r.read())
        check("A3 /style 空请求体仍回 ok:false", empty.get("ok") is False, str(empty)[:80])
        req = urllib.request.Request(addr + "/quit", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            quit_body = json.loads(r.read())
        check("A3 /quit 空体仍回 ok:true", quit_body.get("ok") is True, str(quit_body)[:80])
        srv.shutdown()
        srv.server_close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_home_jobs() -> None:
    """A5:spawn / launch 两条任务路径与状态板 JSON 字段不变。"""
    tmp = Path(tempfile.mkdtemp(prefix="webapp-jobs-"))
    try:
        h = build_home(tmp)
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            idx = h.spawn("验收子进程", [sys.executable, "-c", "pass"], kind="launch")
            h.spawn("验收启动页", [sys.executable, "-c", "import sys; sys.exit(3)"], kind="launch")
            time.sleep(1.2)
            check("A5 launch 任务退出不联动主页", h.jobs[idx]["st"] == "done", str(h.jobs[idx]))
            status, _, data = fetch(addr, "/jobs")
            jobs = json.loads(data)["jobs"]
            fields = {"idx", "st", "label", "line", "lines"}
            check("A5 任务状态板字段不变",
                  status == 200 and jobs and fields <= set(jobs[0]),
                  f"{jobs[:1]}")
            alive = fetch(addr, "/ping")[0] == 200
            check("A5 主页在 launch 任务退出后仍存活", alive)
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_page_js() -> None:
    """三个页面的内联 JS 必须能被解析器接受。

    页面是一整段 ``<script>``:任何一处 Python 转义写错(如把 JS 的 ``'\\n'``
    写成 ``'\n'``)都会让整段脚本语法错误,页面上的所有按钮与列表静默失效。
    没有 node 时跳过(只做语法检查,不执行页面逻辑)。
    """
    import re
    import shutil as _shutil
    import subprocess as _sp
    import tempfile as _tf

    from jpsub import edit as edit_mod
    from jpsub import home as home_mod
    from jpsub import mask as mask_mod

    if not _shutil.which("node"):
        print("[skip] 无 node,跳过页面 JS 语法检查")
        return
    for name, src in (("home", home_mod._PAGE), ("edit", edit_mod._PAGE), ("mask", mask_mod._PAGE)):
        text = re.sub(r"@@[A-Z_]+@@", "0", src)  # 占位符换成数字,便于解析
        scripts = re.findall(r"<script>(.*?)</script>", text, re.S)
        check(f"页面 JS {name} 含内联脚本", bool(scripts))
        for i, js in enumerate(scripts):
            fp = Path(_tf.mkdtemp(prefix="pagejs-")) / f"{name}{i}.js"
            fp.write_text(js, encoding="utf-8")
            r = _sp.run(["node", "--check", str(fp)], capture_output=True, text=True)
            detail = r.stderr.strip().splitlines()
            check(f"页面 JS {name}#{i} 语法正确", r.returncode == 0,
                  detail[1].strip() if len(detail) > 1 else r.stderr.strip()[:200])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(TOOLS), action="append")
    args = ap.parse_args()
    names = args.only or sorted(TOOLS)

    check_sources()
    check_import_isolation()
    check_page_js()
    check_http(names)
    if not args.only or "edit" in names:
        check_idle_quit()
    if not args.only or "edit" in names:
        check_request_semantics()
    if not args.only or "home" in names:
        check_home_jobs()

    total = PASSES + len(FAILS)
    print(f"\n通过 {PASSES} 项,失败 {len(FAILS)} 项(共 {total} 项)")
    if FAILS:
        for name in FAILS:
            print(f"  失败:{name}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
