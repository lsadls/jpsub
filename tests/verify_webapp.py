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
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness
import webkit

# 验收启动的主页会写日志:指到临时目录,别把测试噪音混进项目根 logs/
os.environ.setdefault("JPSUB_LOG_DIR", harness.scratch(prefix="jpsub_logs_"))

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


def wait_until(pred, timeout: float = 5.0) -> bool:
    """等某个状态变成期望值(有上限),替代固定 sleep 的定时断言。

    固定 sleep 在慢机器上假失败、在快机器上白等;这里条件一成立就返回。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


# ---------------------------------------------------------------- 源码检查


def src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _self_path_uses(text: str) -> list[int]:
    """源码里用到 self.path 的行号(用 AST 找属性访问,不靠缩进/子串匹配)。"""
    import ast

    hits: list[int] = []
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "path"
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
        ):
            hits.append(node.lineno)
    return sorted(hits)


def _func_imports(text: str, mod: str) -> list[int]:
    """函数体内的 import 行号(AST:顶层导入不随每次调用重跑,函数内导入才是问题)。"""
    import ast

    hits: list[int] = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Import):
                names = [a.name for a in sub.names]
            elif isinstance(sub, ast.ImportFrom):
                names = [sub.module or ""]
            else:
                continue
            if any(n == mod or n.startswith(mod + ".") for n in names):
                hits.append(sub.lineno)
    return sorted(hits)


def check_sources() -> None:
    """A1/A2:骨架接口存在,三个工具里不再有旧的重复实现。"""
    from jpsub import webapp

    for sym in ("App", "Route", "Request", "serve", "render_page", "IdleQuit"):
        check(f"A1 webapp 公开 {sym}", hasattr(webapp, sym))

    tools = {"home": "jpsub/home.py", "mask": "jpsub/mask.py", "edit": "jpsub/edit.py"}
    for name, rel in tools.items():
        text = src(rel)
        check(
            f"A1 {name} 无 self.path 比较链",
            not _self_path_uses(text),
            f"{rel}:{_self_path_uses(text)}",
        )
        check(
            f"A1 {name} 无函数内 import urllib.parse",
            not _func_imports(text, "urllib.parse"),
            f"{rel}:{_func_imports(text, 'urllib.parse')}",
        )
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
    check(
        "A1 import jpsub.webapp 不引入工具模块",
        out.returncode == 0 and not out.stdout.strip(),
        out.stdout.strip() or out.stderr.strip()[-200:],
    )


# ---------------------------------------------------------------- HTTP 比对


def fetch(addr: str, path: str, method: str = "GET") -> tuple[int, str, bytes]:
    req = urllib.request.Request(
        addr + path, data=None if method == "GET" else b"{}", method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def post_json(addr: str, path: str, body: dict) -> dict:
    """POST JSON 并解析 JSON 响应(主页的 /job/*、/login-cookie 等)。"""
    req = urllib.request.Request(
        addr + path,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"ok": False, "err": f"HTTP {e.code}"}


TEXT = "<文本>"  # golden 里的占位符:任意非空文本。只钉结构与数值,不钉中文文案


def same_shape(want, got, path: str = "") -> str:
    """按 golden 校验响应 JSON:结构/布尔/数值必须一致,文本只要求非空。"""
    where = path or "/"
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return f"{where} 应为对象,实际 {type(got).__name__}"
        if set(want) != set(got):
            return f"{where} 键不同:期望 {sorted(want)} 实际 {sorted(got)}"
        for k, v in want.items():
            bad = same_shape(v, got[k], f"{path}.{k}")
            if bad:
                return bad
        return ""
    if isinstance(want, list):
        if not isinstance(got, list) or len(want) != len(got):
            return f"{where} 应为长度 {len(want)} 的列表,实际 {got!r}"
        for i, (w, g) in enumerate(zip(want, got, strict=True)):
            bad = same_shape(w, g, f"{path}[{i}]")
            if bad:
                return bad
        return ""
    if want == TEXT:
        if isinstance(got, str) and got.strip():
            return ""
        return f"{where} 应为非空文本,实际 {got!r}"
    if type(want) is not type(got) or want != got:
        return f"{where} 期望 {want!r} 实际 {got!r}"
    return ""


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
        if want.get("file"):
            # 二进制响应(视频字节):直接与 fixture 文件逐字节比对,不钉哈希 ——
            # 哈希只能告诉你"变了",说不出变了什么,也没法一眼看出差多少
            ref = (GOLDEN / name / want["file"]).read_bytes()
            check(
                label,
                data == ref,
                f"{len(data)} 字节 != {want['file']} 的 {len(ref)} 字节",
            )
        elif want.get("html_error"):
            # 404 页由标准库 http.server 生成,正文随 Python 版本变:只钉「是错误页」
            body = data.decode("utf-8", "replace")
            check(
                label,
                "<html" in body.lower() and str(want["status"]) in body,
                body[:200],
            )
        else:
            try:
                got = json.loads(data.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                fail(label, f"响应不是 JSON:{e}")
                continue
            bad = same_shape(want["json"], got)
            check(label, not bad, bad)


def build_home(tmp: Path):
    from jpsub import home as home_mod

    root = tmp / "out"
    root.mkdir(parents=True, exist_ok=True)
    return home_mod.Home(root)


def build_mask(tmp: Path):
    from jpsub import mask as mask_mod
    from jpsub import workdir

    video = tmp / "clip.mp4"
    shutil.copyfile(GOLDEN / "mask" / "clip.mp4", video)
    masks = tmp / "maskwork" / ".jpsub" / "masks.json"
    masks.parent.mkdir(parents=True, exist_ok=True)
    return mask_mod.Picker(video, masks, workdir.WorkDir.at(masks.parent.parent))


def build_edit(tmp: Path):
    from jpsub import edit as edit_mod

    work = tmp / "golden_case_sm99999"
    (work / ".jpsub").mkdir(parents=True, exist_ok=True)
    fixture = ROOT / "tests" / "fixtures" / "pipeline_golden"
    for f in ("screens.json", "cache.json", "style.json"):
        (work / ".jpsub" / f).write_bytes((fixture / f).read_bytes())
    (work / "info.txt").write_text(
        (fixture / "info.txt").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return edit_mod.Editor(work)


TOOLS = {
    "home": (
        build_home,
        [
            ("GET", "/ping"),
            ("GET", "/list"),
            ("GET", "/crop-meta?name=nope"),
            ("GET", "/crop-frame?name=nope"),
            ("GET", "/info?name=nope"),
            ("GET", "/tags?name=nope"),
            ("GET", "/upload-meta?name=nope"),
            ("GET", "/glossary-candidates?name=nope"),
            ("POST", "/upload-video?name=a.txt"),
            ("POST", "/kill"),
            ("POST", "/del"),
            ("GET", "/no-such-endpoint"),
        ],
    ),
    "mask": (
        build_mask,
        [
            ("GET", "/exists"),
            ("GET", "/backups"),
            ("GET", "/video"),
            ("GET", "/no-such-endpoint"),
        ],
    ),
    "edit": (
        build_edit,
        [("GET", "/ping"), ("GET", "/backups"), ("GET", "/no-such-endpoint")],
    ),
}


def srv_of(tool):
    app = getattr(tool, "app", None)
    return app.srv if app is not None else tool.srv


# 整页 HTML 不钉字节(改一行文案就得重算哈希、红了也看不出改了什么),只钉渲染出来的
# 骨架:标题、页面资源引用、脚本标签。JSON 端点的响应体仍由 A3 的 golden 逐字比对。
MARKERS = {
    "mask": (
        "<!doctype html>",
        "<title>",
        "<video",
        "/web/common.css",
        "/web/mask.css",
        "/web/mask.js",
    ),
    "edit": (
        "<!doctype html>",
        "<title>",
        "<video",
        "/web/common.css",
        "/web/edit.css",
        "/web/edit.js",
    ),
    "home": (
        "<!doctype html>",
        "<title>",
        "/web/common.css",
        "/web/home.css",
        "/web/home.js",
    ),
}


def check_upload_routes() -> None:
    """上传链路的真实方法:主页 POST /upload-video、打码页 POST /upload。

    这两条曾经"前端 POST、路由只注册 GET"和"响应缺 ok 字段",而基线只按 GET 探测
    /upload-video、完全不测 /upload,于是功能整条走不通却全绿。
    """
    import io

    from PIL import Image

    tmp = Path(harness.scratch(prefix="webapp-upl-"))
    home = build_home(tmp)
    srv = srv_of(home)
    threading.Thread(
        target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
    ).start()
    addr = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        status, _, data = fetch(addr, "/upload-video?name=a.txt", "POST")
        ctype = data[:1]
        check(
            "A7 主页上传走 POST 路由",
            status == 200 and ctype == b"{",
            f"{status} {data[:120]!r}",
        )
    finally:
        srv.shutdown()
        srv.server_close()

    tmp2 = Path(harness.scratch(prefix="webapp-upl2-"))
    pk = build_mask(tmp2)
    srv2 = srv_of(pk)
    threading.Thread(
        target=lambda: srv2.serve_forever(poll_interval=0.05), daemon=True
    ).start()
    addr2 = f"http://127.0.0.1:{srv2.server_address[1]}"
    try:
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), (0, 128, 255)).save(buf, "PNG")
        body = (
            b'--B\r\nContent-Disposition: form-data; name="f"; filename="a.png"\r\n'
            b"Content-Type: image/png\r\n\r\n" + buf.getvalue() + b"\r\n--B--\r\n"
        )
        req = urllib.request.Request(
            addr2 + "/upload",
            data=body,
            method="POST",
            headers={"Content-Type": "multipart/form-data; boundary=B"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            got = json.loads(r.read().decode())
        check(
            "A7 打码页上传返回 ok 与绝对路径",
            got.get("ok") is True and Path(got.get("name", "")).is_file(),
            str(got),
        )
        check(
            "A7 上传图落在工作目录 .jpsub/mask_img/",
            ".jpsub/mask_img" in str(got.get("name", "")),
            str(got.get("name")),
        )
    finally:
        srv2.shutdown()
        srv2.server_close()


def check_home_upload_route() -> None:
    """A7 主页 POST /upload(投稿):参数组装成 `upload <work>` 子命令,不真跑。

    这条路此前零覆盖——它会 spawn 真投稿子进程,测试不敢碰,于是"投稿弹窗填的
    参数没传下去"这类回归全绿。做法:替换 app.spawn 记录调用(不启动进程),
    断言缺目录不 spawn、有目录时 title/desc/tags/video/tid/delay 都进了 argv。
    """
    tmp = Path(harness.scratch(prefix="webapp-uproute-"))
    home = build_home(tmp)
    work = tmp / "out" / "条目A"
    work.mkdir(parents=True, exist_ok=True)
    (work / "a.mp4").write_bytes(b"x")
    calls: list[list[str]] = []
    home.spawn = lambda desc, cmd, **kw: (calls.append(list(cmd)), 0)[1]
    srv = srv_of(home)
    threading.Thread(
        target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
    ).start()
    addr = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        got = post_json(addr, "/upload", {"name": "没有这个条目"})
        check(
            "A7 主页投稿:工作目录不存在时不 spawn",
            got.get("ok") is False and not calls,
            f"{got} calls={calls}",
        )
        got = post_json(
            addr,
            "/upload",
            {
                "name": "条目A",
                "title": "标题T",
                "desc": "简介D",
                "tags": "a,b",
                "video": "a.mp4",
                "tid": 21,
                "delay": 3600,
            },
        )
        cmd = calls[-1] if calls else []
        tail = cmd[cmd.index("upload") :] if "upload" in cmd else []
        check(
            "A7 主页投稿:参数原样转成 upload 子命令",
            got.get("ok") is True
            and tail
            == [
                "upload",
                str(work),
                "--video",
                "a.mp4",
                "--title",
                "标题T",
                "--desc",
                "简介D",
                "--tags",
                "a,b",
                "--tid",
                "21",
                "--delay",
                "3600",
            ],
            f"{got} argv={tail}",
        )
        # 已投稿重投:页面弹窗确认后才带 force,服务端转成 --force
        got = post_json(
            addr, "/upload", {"name": "条目A", "title": "标题T", "force": True}
        )
        cmd = calls[-1] if calls else []
        tail = cmd[cmd.index("upload") :] if "upload" in cmd else []
        check(
            "A7 主页投稿:force 确认后转成 --force",
            got.get("ok") is True and "--force" in tail,
            f"{got} argv={tail}",
        )
        got = post_json(addr, "/upload", {"name": "条目A", "title": "标题T"})
        cmd = calls[-1] if calls else []
        tail = cmd[cmd.index("upload") :] if "upload" in cmd else []
        check(
            "A7 主页投稿:未确认时不带 --force",
            got.get("ok") is True and "--force" not in tail,
            f"{got} argv={tail}",
        )
        # 弹窗里改的前缀随本次投稿生效(不落盘):空串也要传下去,不能落回 .env 的旧值
        got = post_json(
            addr, "/upload", {"name": "条目A", "title": "T", "prefix": "[搬运] "}
        )
        tail = calls[-1] if calls else []
        check(
            "A7 主页投稿:弹窗前缀转成 --prefix",
            got.get("ok") is True
            and "--prefix" in tail
            and tail[tail.index("--prefix") + 1] == "[搬运] ",
            f"{got} argv={tail}",
        )
        got = post_json(addr, "/upload", {"name": "条目A", "title": "T", "prefix": ""})
        tail = calls[-1] if calls else []
        check(
            "A7 主页投稿:空前缀也传下去(不改用已保存前缀)",
            got.get("ok") is True
            and "--prefix" in tail
            and tail[tail.index("--prefix") + 1] == "",
            f"{got} argv={tail}",
        )
        # 已投稿条目打开投稿弹窗:不再报错,元信息照给,并带回旧投稿记录
        from unittest import mock

        from jpsub import upload as upload_mod

        (work / "upload.json").write_text(
            '{"bvid":"BV1old","aid":7,"time":"2026-01-01"}', encoding="utf-8"
        )
        meta = {
            "title": "T",
            "orig_title": "T",
            "desc": "D",
            "tags": "a",
            "tid": 22,
            "delay": 0,
            "source": "u",
        }
        with mock.patch.object(upload_mod, "build_meta", return_value=meta):
            _, _, body = fetch(
                addr, "/upload-meta?name=" + urllib.parse.quote("条目A", safe="")
            )
        got = json.loads(body)
        check(
            "A7 主页投稿:已投稿仍返回元信息并带 uploaded",
            got.get("ok") is True
            and (got.get("uploaded") or {}).get("bvid") == "BV1old"
            and got.get("title") == "T",
            str(got),
        )
    finally:
        srv.shutdown()
        srv.server_close()


def check_http(names: list[str]) -> None:
    for name in names:
        build, endpoints = TOOLS[name]
        tmp = Path(harness.scratch(prefix=f"webapp-{name}-"))
        tool = build(tmp)
        srv = srv_of(tool)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda srv=srv: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            compare_endpoints(name, addr, endpoints)
            status, ctype, data = fetch(addr, "/")
            html = data.decode("utf-8", "replace")
            missing = [m for m in MARKERS[name] if m not in html]
            check(
                f"A4 {name} 页面关键标记",
                status == 200 and not missing,
                f"缺少 {missing}",
            )
            check(f"A4 {name} 页面 Content-Type", "text/html" in ctype, ctype)
        finally:
            srv.shutdown()
            srv.server_close()
            shutil.rmtree(tmp, ignore_errors=True)


def check_idle_quit() -> None:
    """A4:页面关闭 beacon(/quit)后无新请求才关闭服务;期间有请求则继续服务。"""

    tmp = Path(harness.scratch(prefix="webapp-idle-"))
    try:
        tool = build_edit(tmp)
        srv = srv_of(tool)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        tool.idle.timeout = 0.4  # 只验行为,不等默认 1.5s 窗口
        timeout = getattr(tool.idle, "timeout", 0.4)

        port = srv.server_address[1]

        def alive() -> bool:
            """纯 TCP 探活:不产生 HTTP 请求,因此不会刷新空闲计时。"""
            import socket

            with socket.socket() as sock:
                sock.settimeout(0.5)
                return sock.connect_ex(("127.0.0.1", port)) == 0

        # 发 /quit 后继续轮询:请求续期,服务不关
        post_json(addr, "/quit", {"from": "button"})
        for _ in range(4):
            time.sleep(0.15)
            fetch(addr, "/ping")
        check("A4 /quit 后仍有请求时不关闭", alive())
        check("A4 有请求时 /ping 仍可用", fetch(addr, "/ping")[0] == 200)

        # 再发 /quit 后保持静默:超过阈值后关闭
        post_json(addr, "/quit", {"from": "button"})
        deadline = time.time() + timeout * 4 + 1.5
        while time.time() < deadline and alive():
            time.sleep(0.2)
        check("A4 /quit 后无请求则关闭服务", not alive(), "服务仍在运行")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_request_semantics() -> None:
    """A3 补充:精确端点不接受 query 串;非法 JSON 仍回 {"ok": false}。"""

    tmp = Path(harness.scratch(prefix="webapp-sem-"))
    try:
        tool = build_edit(tmp)
        srv = srv_of(tool)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        status, _, _ = fetch(addr, "/ping?x=1")
        check("A3 精确端点带 query 仍 404", status == 404, f"状态码 {status}")
        req = urllib.request.Request(addr + "/style", data=b"not-json", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        check("A3 非法 JSON 回 ok:false", body.get("ok") is False, str(body)[:80])
        req = urllib.request.Request(addr + "/style", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            empty = json.loads(r.read())
        check(
            "A3 /style 空请求体仍回 ok:false", empty.get("ok") is False, str(empty)[:80]
        )
        req = urllib.request.Request(addr + "/quit", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            quit_body = json.loads(r.read())
        # 统一契约后 /quit 要有 {"from": ...}:空体属于参数非法,回 ok:false + 中文原因
        check(
            "A3 /quit 空体回 ok:false 并说明原因",
            quit_body.get("ok") is False and "退出" in str(quit_body.get("err", "")),
            str(quit_body)[:80],
        )
        srv.shutdown()
        srv.server_close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_edit_long_sents() -> None:
    """编辑页长文展开:sents 只给带整屏 text 的 OCR 屏,视觉整读屏直接用子项。"""
    from jpsub import edit as edit_mod
    from jpsub import handoff, segment, workdir
    from jpsub.cache import TranslationCache

    tmp = Path(harness.scratch(prefix="webapp-edit-sents-"))
    try:
        work = tmp / "work"
        wd = workdir.WorkDir.at(work)
        src = "地球の大気に触れて蒸発し、雲となり雨となって降り注いだ。"
        tr = "接触到地球的大气后蒸发，化作云又变成雨倾注而下。"
        wd.write_screens(
            [
                # 视觉整读屏(无 text):子项就是 screens.json 的字幕,长文不另拆
                handoff.Screen(0.0, 5.0, [segment.Segment(0.0, 5.0, src, tr=tr)]),
                # OCR 屏(带整屏 text):sents 用缓存单句译文展开
                handoff.Screen(
                    5.0,
                    10.0,
                    [
                        segment.Segment(
                            5.0, 10.0, "最初の句。次の句。", tr="第一句。第二句。"
                        )
                    ],
                    text="最初の句。次の句。",
                ),
            ]
        )
        cache = TranslationCache(wd.cache)
        cache.put(src, tr)  # 视觉整读只写整条键
        cache.put("最初の句。", "第一句。")
        cache.put("次の句。", "第二句。")
        cache.save()
        rows = edit_mod._read_rows(work)
        check(
            "编辑长文视觉整读屏不另拆 sents(直接用 screens.json 子项)",
            rows[0]["sents"] == [] and rows[0]["text"] == tr,
            str(rows[0]),
        )
        check(
            "编辑长文 OCR 屏 sents 来自缓存单句译文",
            [s["t"] for s in rows[1]["sents"]] == ["第一句。", "第二句。"],
            str(rows[1]["sents"]),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_home_jobs() -> None:
    """A5:spawn / launch 两条任务路径与状态板 JSON 字段不变。"""
    tmp = Path(harness.scratch(prefix="webapp-jobs-"))
    try:
        h = build_home(tmp)
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            idx = h.spawn("验收子进程", [sys.executable, "-c", "pass"], kind="launch")
            h.spawn(
                "验收启动页",
                [sys.executable, "-c", "import sys; sys.exit(3)"],
                kind="launch",
            )
            end = time.time() + 5
            while time.time() < end and h.jobs[idx]["st"] != "done":
                time.sleep(0.05)
            check(
                "A5 launch 任务退出不联动主页",
                h.jobs[idx]["st"] == "done",
                str(h.jobs[idx]),
            )
            snap = webkit.sse_frame(addr, "jobs")
            jobs = snap["jobs"]
            fields = {"idx", "st", "label", "line", "lines"}
            check(
                "A5 任务状态板字段不变",
                bool(jobs) and fields <= set(jobs[0]),
                f"{jobs[:1]}",
            )
            alive = fetch(addr, "/ping")[0] == 200
            check("A5 主页在 launch 任务退出后仍存活", alive)
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_home_inline_queue() -> None:
    """A6:内联任务串行排队时状态行要说清在等谁,运行中/OCR 进度要实时更新。

    旧实现只有一句「排队/加载模型中…」(本地模型时代的残留),两个任务一起提交时
    两个都停在这句上,用户无法判断是排队还是在跑,也不知道进度。
    """
    from jpsub import pipeline

    tmp = Path(harness.scratch(prefix="webapp-queue-"))
    orig = pipeline.run
    order: list[str] = []
    opened: list[bool] = []
    gates = {"aa": threading.Event(), "bb": threading.Event()}
    fins = {"aa": threading.Event(), "bb": threading.Event()}

    def fake_run(req):
        name = req.extract.work.name
        order.append(name)
        opened.append(req.open_editor)
        gates[name].wait(5)  # 由测试放行,精确控制状态行检查时机
        for i in range(2):
            if req.extract.progress:
                req.extract.progress(i + 1, 2)
        fins[name].wait(5)  # 停在最后一帧上,便于断言状态行

    pipeline.run = fake_run
    try:
        h = build_home(tmp)
        for name in ("aa", "bb"):
            h._spawn_inline(
                pipeline.RunRequest(
                    extract=pipeline.ExtractRequest(
                        video=h.root / f"{name}.mp4", work=h.root / name
                    )
                ),
                "OCR",
            )
        first, second = h.jobs[-2], h.jobs[-1]
        check("A6 第二个任务提示在排队", "排队中" in second["line"], second["line"])
        check("A6 排队任务不冒充在跑", "运行中" not in second["line"], second["line"])
        check(
            "A6 运行中任务状态行更新",
            wait_until(lambda: first["line"] == "运行中…"),
            first["line"],
        )
        check("A6 排队任务保持排队提示", "排队中" in second["line"], second["line"])
        gates["aa"].set()
        check(
            "A6 OCR 进度写到状态行",
            wait_until(lambda: first["line"] == "OCR 2/2 帧"),
            first["line"],
        )
        fins["aa"].set()
        gates["bb"].set()
        check(
            "A6 前一个完成后后一个接着跑",
            wait_until(lambda: second["line"] == "OCR 2/2 帧"),
            second["line"],
        )
        fins["bb"].set()
        check(
            "A6 两个任务串行跑完",
            wait_until(lambda: order == ["aa", "bb"]),
            str(order),
        )
        check(
            "A6 完成后状态行显示已完成",
            wait_until(
                lambda: [j["line"] for j in (first, second)] == ["已完成", "已完成"]
            ),
            str([j["line"] for j in (first, second)]),
        )
        check("A6 网页任务不开译文调整器", opened == [False, False], str(opened))
        check(
            "A6 已去掉加载模型旧提示",
            all("加载模型" not in j["line"] for j in h.jobs),
            str([j["line"] for j in h.jobs]),
        )
    finally:
        pipeline.run = orig
        shutil.rmtree(tmp, ignore_errors=True)


def check_home_job_labels() -> None:
    """A6:任务列表里的名字必须就是用户点的那个按钮的文案(全过程一致),
    不能出现点「重新OCR」却显示「抽帧」这类对不上的情况。"""
    from jpsub import pipeline

    tmp = Path(harness.scratch(prefix="webapp-labels-"))
    orig_run = pipeline.run
    pipeline.run = lambda req: None  # 内联任务不真跑,只看任务名
    try:
        h = build_home(tmp)
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        video = h.root / "aa.mp4"
        video.write_bytes(b"")
        spawned: list[str] = []
        h.spawn = lambda desc, cmd, label="", kind="long", show=False: (
            spawned.append(label) or 0
        )
        try:
            # 显式端点:动作在路径里,请求体只有具名字段
            cases = (
                (
                    "/job/run",
                    {"force": True, "label": "重新OCR翻译", "path": str(video)},
                    "重新OCR翻译",
                ),
                (
                    "/job/extract",
                    {
                        "force": True,
                        "notrans": True,
                        "label": "重新OCR",
                        "path": str(video),
                    },
                    "重新OCR",
                ),
                (
                    "/job/run",
                    {"notrans": True, "label": "OCR", "path": str(video)},
                    "OCR",
                ),
                (
                    "/job/download",
                    {"notrans": True, "label": "下载不翻译", "url": "sm1"},
                    "下载不翻译",
                ),
            )
            for path, payload, _want in cases:
                _post_json(addr, path, payload)
            wait_until(lambda: len(h.jobs) >= 4 and spawned)
            inline = [j["label"] for j in h.jobs]
            for i, (_path, _payload, want) in enumerate(cases[:3]):
                check(
                    f"A6 内联任务名等于按钮文案「{want}」",
                    i < len(inline) and inline[i].endswith(want),
                    str(inline),
                )
            check(
                "A6 子进程任务名等于按钮文案「下载不翻译」",
                spawned and spawned[-1].endswith("下载不翻译"),
                str(spawned),
            )
            # 识别下拉:vision/ocr 要落成 extract.vision,auto 交给 .env 判定
            seen: list[bool] = []
            seen_long: list[bool | None] = []
            orig_inline = h._spawn_inline

            def spy(req, op=""):
                seen.append(bool(req.extract.vision))
                seen_long.append(None if req.translate is None else req.translate.long)
                return orig_inline(req, op=op)

            h._spawn_inline = spy  # 只在这段内窥探,下面的用例要看到真实任务入队
            from jpsub import settings as _settings

            auto = _settings.pick_workflow(str(_settings.CROP)) == "vision"
            for wf, want in (("vision", True), ("ocr", False), ("auto", auto)):
                n0 = len(seen)
                r = _post_json(addr, "/job/run", {"path": str(video), "workflow": wf})
                if not r.get("ok"):
                    fail(f"A6 识别下拉 {wf} 提交失败", str(r))
                check(
                    f"A6 识别下拉 {wf} → 视觉整读={want}",
                    wait_until(
                        lambda n0=n0, want=want: len(seen) > n0 and seen[-1] == want
                    ),
                    str(seen),
                )
            # 长文下拉三态:1→--long(True)、0→--no-long(False)、auto→不传(None)
            for lv, want in (("1", True), ("0", False), ("auto", None)):
                n0 = len(seen_long)
                r = _post_json(addr, "/job/run", {"path": str(video), "long": lv})
                if not r.get("ok"):
                    fail(f"A6 长文下拉 {lv} 提交失败", str(r))
                check(
                    f"A6 长文下拉 {lv} → translate.long={want}",
                    wait_until(
                        lambda n0=n0, want=want: (
                            len(seen_long) > n0 and seen_long[-1] == want
                        )
                    ),
                    str(seen_long),
                )
            h._spawn_inline = orig_inline
            # 下载按钮也要跟「识别」下拉:下载后的识别由同一条命令继续跑
            dl_argv: list[list[str]] = []
            orig_spawn = h.spawn

            def spy_spawn(desc, cmd, label="", kind="long", show=False):
                dl_argv.append(list(cmd))
                return orig_spawn(desc, cmd, label=label, kind=kind, show=show)

            h.spawn = spy_spawn
            _post_json(addr, "/job/download", {"url": "sm1", "workflow": "vision"})
            wait_until(lambda: bool(dl_argv))
            _post_json(addr, "/job/download", {"url": "sm1", "long": "0"})
            wait_until(lambda: len(dl_argv) > 1)
            h.spawn = orig_spawn
            check(
                "A6 下载任务也带上识别下拉",
                bool(dl_argv) and "--vision" in dl_argv[0],
                str(dl_argv),
            )
            check(
                "A6 下载任务带上长文下拉",
                len(dl_argv) > 1 and "--no-long" in dl_argv[1],
                str(dl_argv),
            )
            badl = _post_json(addr, "/job/run", {"path": str(video), "long": "??"})
            check(
                "A6 未知长文取值给中文原因",
                badl.get("ok") is False and "长文取值" in badl.get("err", ""),
                str(badl),
            )
            bad = _post_json(addr, "/job/run", {"path": str(video), "workflow": "??"})
            check(
                "A6 未知识别工作流给中文原因",
                bad.get("ok") is False and "识别工作流" in bad.get("err", ""),
                str(bad),
            )
            # 没有 label(旧前端/命令行调用)时退回子命令默认名,不能变成空名
            n0 = len(h.jobs)
            _post_json(addr, "/job/run", {"path": str(video)})
            check(
                "A6 缺按钮文案时回退默认任务名",
                wait_until(
                    lambda n0=n0: (
                        len(h.jobs) > n0 and h.jobs[-1]["label"].endswith("翻译")
                    )
                ),
                h.jobs[-1]["label"] if h.jobs else "无任务",
            )
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        pipeline.run = orig_run
        shutil.rmtree(tmp, ignore_errors=True)


def _post_json(addr: str, path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        addr + path,
        method="POST",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read())


def check_api_config() -> None:
    """A5:主页「AI 接口」三组配置存在 .env,切换/保存只动 AI 相关行。"""
    from jpsub import settings

    tmp = Path(harness.scratch(prefix="webapp-apicfg-"))
    env = tmp / ".env"
    env.write_text(
        'X_KEEP = "keep"  # 别的配置\n'
        'API_BASE = "http://old/v1"\n'
        'API_KEY = "old-key"  # 行尾注释\n'
        'MODEL = "old-model"\n',
        encoding="utf-8",
    )
    saved_root = settings.program_root
    keys = [
        *settings.profile_keys(1),
        *settings.profile_keys(2),
        *settings.profile_keys(3),
        "AI_PROFILE",
    ]
    saved = {k: getattr(settings, k) for k in keys}
    try:
        settings.program_root = lambda: tmp
        settings._load_user_settings()  # 让 settings 读临时 .env,而不是项目根的
        settings.apply_profile()
        h = build_home(tmp)
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            status, _, data = fetch(addr, "/api-config")
            got = json.loads(data)
            check(
                "A5 GET /api-config 返回三组与生效来源",
                status == 200
                and got["ok"]
                and len(got["profiles"]) == 3
                and got["profiles"][0]["api_base"] == "http://old/v1"
                and {"current", "source", "effective_base", "effective_model"}
                <= set(got),
                str(got)[:200],
            )
            status, _, udata = fetch(addr, "/usage")
            check(
                "A5 GET /usage 返回用量文本",
                status == 200 and "text" in json.loads(udata),
                udata[:80],
            )

            three = [
                {"slot": 1, "api_base": "http://p1/v1", "api_key": "k1", "model": "m1"},
                {"slot": 2, "api_base": "http://p2/v1", "api_key": "k2", "model": "m2"},
                {"slot": 3, "api_base": "", "api_key": "", "model": ""},
            ]
            saved_ok = _post_json(
                addr, "/api-config", {"profiles": three, "current": 2}
            )["ok"]
            text = env.read_text(encoding="utf-8")
            check(
                "A5 POST 三组写回 .env",
                saved_ok
                and 'API_BASE_2 = "http://p2/v1"' in text
                and 'API_KEY_3 = ""' in text
                and 'AI_PROFILE = "2"' in text,
                text,
            )
            check("A5 保存不碰其它配置行", 'X_KEEP = "keep"  # 别的配置' in text)
            check(
                "A5 已有键原地改值(保留行尾注释)",
                'API_KEY = "k1"  # 行尾注释' in text,
                text,
            )
            check(
                "A5 切换当前组立即生效",
                settings.current_profile() == 2 and settings.MODEL == "m2",
                f"{settings.current_profile()} {settings.MODEL}",
            )

            bad = _post_json(
                addr,
                "/api-config",
                {
                    "profiles": [
                        {"slot": 1, "api_base": "", "api_key": "", "model": ""}
                    ],
                    "current": 1,
                },
            )
            check("A5 当前组缺端点/模型拒绝保存", bad["ok"] is False, str(bad))
            bad2 = _post_json(addr, "/api-config", {"profiles": [], "current": 1})
            check("A5 空配置拒绝保存", bad2["ok"] is False, str(bad2))
            bad3 = _post_json(addr, "/api-config", {"profiles": three, "current": 9})
            check("A5 当前组越界拒绝保存", bad3["ok"] is False, str(bad3))

            # 打桩 ai.chat 让它抛连接错误:不去连真 socket(端口 1),
            # 结果与宿主网络/代理设置无关
            from jpsub import ai as _ai

            orig_chat = _ai.chat

            def boom(*a, **k):
                raise OSError("Connection refused")

            _ai.chat = boom
            try:
                t = _post_json(
                    addr,
                    "/api-test",
                    {
                        "slot": 1,
                        "api_base": "http://api.test/v1",
                        "api_key": "k",
                        "model": "m",
                    },
                )
            finally:
                _ai.chat = orig_chat
            check(
                "A5 测试连接失败返回可读原因",
                t["ok"] is False and "Connection refused" in str(t.get("err", "")),
                str(t),
            )
            t2 = _post_json(
                addr,
                "/api-test",
                {"slot": 3, "api_base": "", "api_key": "", "model": ""},
            )
            check(
                "A5 空组测试连接提示补全",
                t2["ok"] is False and "都要填" in t2["err"],
                str(t2),
            )
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        settings.program_root = saved_root
        # 只还原快照,不重读程序根 .env:验收不该依赖用户真实配置,
        # 真实 .env 缺失或损坏也不该让本脚本报错
        for k, v in saved.items():
            setattr(settings, k, v)
        shutil.rmtree(tmp, ignore_errors=True)


def check_config_paths() -> None:
    """A5:配置/状态文件一律落程序根目录,不再写用户主目录 ~/.jpsub。"""
    from jpsub import aiassist, download, ocr, pipeline, settings, upload

    root = settings.program_root()
    data = root / "data"
    check(
        "A5 用量统计落 data/",
        aiassist.usage_path() == data / "usage.json",
        str(aiassist.usage_path()),
    )
    check(
        "A5 百度 OCR 额度状态落 data/",
        ocr.BaiduOcrEngine._state_file() == data / "baidu_ocr_state.json",
        str(ocr.BaiduOcrEngine._state_file()),
    )
    check(
        "A5 投稿 cookie 不落文件(真源只有 .env 的 BILI_COOKIE)",
        not hasattr(upload, "cookie_path")
        and not hasattr(settings, "BILIUP_COOKIE")
        and callable(upload.cookie_doc),
        f"cookie_path={hasattr(upload, 'cookie_path')} "
        f"BILIUP_COOKIE={hasattr(settings, 'BILIUP_COOKIE')}",
    )
    ignored = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    check("A5 data/ 已 gitignore", "/data/" in ignored, str(ignored[-8:]))
    # 术语表:用自建的程序根 glossary.txt —— 不依赖真实 glossary.txt,
    # 期望值写死在这里,不用被测的 glossary_sub 算期望(否则永远自证通过)
    tmp_gl = Path(harness.scratch(prefix="webapp-gloss-"))
    saved_root = settings.program_root
    saved_gl_file = settings.GLOSSARY_FILE
    try:
        tmp_gl.mkdir(parents=True, exist_ok=True)
        (tmp_gl / "glossary.txt").write_text(
            "ホモ\t木毛\n淫夢\t淫梦\n", encoding="utf-8"
        )
        settings.program_root = lambda: tmp_gl
        settings.GLOSSARY_FILE = ""  # 真实 .env 指定的表不参与,否则期望对不上
        want_gloss = {"ホモ": "木毛", "淫夢": "淫梦"}
        empty = root / "no_such_work"
        check(
            "A5 翻译侧术语表读程序根 glossary.txt",
            pipeline.load_glossary(empty) == want_gloss,
            str(pipeline.load_glossary(empty)),
        )
        check(
            "A5 下载侧术语表读同一份 glossary.txt",
            download._load_glossary() == want_gloss,
            str(download._load_glossary()),
        )
        # info.txt 只有原简介与标签过术语表:标题/原作者是源站原文(替换后对不上原投稿)
        raw_title, raw_tags, raw_uploader = "淫夢を語る", ["淫夢"], "淫夢投稿者"
        txt = download.render_info(
            {
                "title": raw_title,
                "uploader": raw_uploader,
                "description": "ホモ\nhttps://mega.nz/x",
                "tags": raw_tags,
                "upload_date": "20240102",
                "webpage_url": "https://www.nicovideo.jp/watch/sm1?track=1",
            },
            vid="sm1",
            url="",
        )
        check(
            "A5 下载 info 的标题/原作者保留原文",
            f"原标题:{raw_title}" in txt and f"原作者:{raw_uploader}" in txt,
            txt.replace("\n", " | ")[:160],
        )
        check(
            "A5 下载 info 的原简介/标签过术语表",
            "标签:淫梦" in txt and "原简介:木毛" in txt,
            txt.replace("\n", " | ")[:160],
        )
        check("A5 下载 info 剔除网盘行", "mega.nz" not in txt, txt)
        check("A5 下载 info 标签不残留敏感词原文", "淫夢," not in txt, txt)

        # 文本级替换(/info-save 用):只动原简介段与标签行
        got = download.glossary_sub_info(
            "https://www.nicovideo.jp/watch/sm1\n"
            "原标题:淫夢を語る\n"
            "原作者:淫夢投稿者\n"
            "投稿时间:2024-01-02\n"
            "原简介:ホモの話\n"
            "続きの行 淫夢\n"
            "标签:淫夢,ホモ\n"
        )
        check(
            "A5 info 文本替换只覆盖原简介段与标签行",
            "原标题:淫夢を語る" in got
            and "原作者:淫夢投稿者" in got
            and "https://www.nicovideo.jp/watch/sm1" in got
            and "原简介:木毛の話" in got
            and "続きの行 淫梦" in got
            and "标签:淫梦,木毛" in got,
            got.replace("\n", " | "),
        )
    finally:
        settings.program_root = saved_root
        settings.GLOSSARY_FILE = saved_gl_file
        shutil.rmtree(tmp_gl, ignore_errors=True)

    tmp = Path(harness.scratch(prefix="webapp-cfg-"))
    try:
        h = build_home(tmp)
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            got = json.loads(fetch(addr, "/glossary?scope=global&name=")[2])
            prog = root / "glossary.txt"
            check(
                "A5 主页术语表全局指向程序根",
                got["ok"]
                and got["path"] == str(prog)
                and got["text"] == prog.read_text(encoding="utf-8"),
                str(got.get("path")),
            )
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_bili_login() -> None:
    """A5:主页「登录B站」——只复用浏览器 cookie,不扫码;解析/校验/落盘/错误路径。"""
    from jpsub import bili_login
    from jpsub import settings as settings_mod

    tmp = Path(harness.scratch(prefix="webapp-login-"))
    real_env_path = settings_mod.env_path
    # 登录态真源是程序根 .env 的 BILI_COOKIE,不落其他文件;
    # 测试把 .env 指到临时目录,不能改真实 .env
    settings_mod.env_path = lambda: tmp / ".env"
    (tmp / ".env").write_text("UPLOAD_TID = 22\n", encoding="utf-8")
    try:
        h = build_home(tmp)
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            got = post_json(addr, "/login-cookie", {"cookie": ""})
            check(
                "A5 登录:空 cookie 被拒",
                not got.get("ok") and "cookie" in got.get("err", ""),
                str(got),
            )

            got = post_json(addr, "/login-cookie", {"cookie": "bili_jct=fake_jct"})
            check(
                "A5 登录:缺 SESSDATA 被拒",
                not got.get("ok") and "SESSDATA" in got.get("err", ""),
                str(got),
            )

            # 校验用 stub:断言「先校验、通过才落盘」,不依赖网络与真实账号
            seen = {}
            real_verify = bili_login.verify

            def fake_verify(cookies, s=None):
                seen["names"] = [c["name"] for c in cookies]
                return "测试用户"

            bili_login.verify = fake_verify
            try:
                got = post_json(
                    addr,
                    "/login-cookie",
                    {"cookie": "SESSDATA=fake_sess; bili_jct=fake_jct; DedeUserID=42"},
                )
            finally:
                bili_login.verify = real_verify
            env = (tmp / ".env").read_text(encoding="utf-8")
            check(
                "A5 登录:只写 .env 的 BILI_COOKIE,不落 cookies 文件",
                got.get("ok")
                and got.get("uname") == "测试用户"
                and seen["names"] == ["SESSDATA", "bili_jct", "DedeUserID"]
                and 'BILI_COOKIE = "SESSDATA=fake_sess; bili_jct=fake_jct; DedeUserID=42"'
                in env
                and "UPLOAD_TID = 22" in env  # 其余行逐字保留
                and not (tmp / "data").exists(),
                f"{got} / env={env[:120]!r}",
            )

            got = json.loads(fetch(addr, "/bili-cookie")[2])
            check(
                "A5 登录:弹窗能读到 .env 里已存的 cookie",
                got["ok"]
                and got["cookie"].startswith("SESSDATA=fake_sess")
                and got["path"] == str(tmp / ".env"),
                str(got)[:120],
            )

            # bili.py 直接吃内存里的 cookie 文档(不联网:login_by_cookies 用桩)
            from jpsub.bili import BiliBili

            class _D:
                pass

            got_doc = {}
            b = BiliBili(_D())
            b.login_by_cookies = lambda c: got_doc.setdefault("doc", c)
            b.login(
                None,
                bili_login.cookie_doc(
                    [
                        {"name": "SESSDATA", "value": "a"},
                        {"name": "bili_jct", "value": "b"},
                    ]
                ),
            )
            check(
                "A5 登录:login 吃内存 cookie 文档、不写文件",
                [c["name"] for c in got_doc["doc"]["cookie_info"]["cookies"]]
                == ["SESSDATA", "bili_jct"]
                and "token_info" in got_doc["doc"]
                and b.persistence_path is None
                and not (tmp / "data").exists(),
                str(got_doc)[:80],
            )
        finally:
            srv.shutdown()
    finally:
        settings_mod.env_path = real_env_path
        shutil.rmtree(tmp, ignore_errors=True)

    # 解析器:浏览器复制的三种形状都要认
    netscape = (
        "# Netscape HTTP Cookie File\n"
        ".bilibili.com\tTRUE\t/\tFALSE\t1900000000\tSESSDATA\ta\n"
        ".bilibili.com\tTRUE\t/\tFALSE\t1900000000\tbili_jct\tb\n"
    )
    cases = {
        "分号": "SESSDATA=a; bili_jct=b",
        "换行": "SESSDATA=a\nbili_jct=b",
        "cookies.json": '{"cookie_info": {"cookies": [{"name": "SESSDATA", "value": "a"}]}}',
        "cookies.txt": netscape,
    }
    got = {
        k: [c["name"] for c in bili_login.parse_cookie_string(v)]
        for k, v in cases.items()
    }
    check(
        "A5 登录:cookie 四种粘贴形状都能解析",
        got
        == {
            "分号": ["SESSDATA", "bili_jct"],
            "换行": ["SESSDATA", "bili_jct"],
            "cookies.json": ["SESSDATA"],
            "cookies.txt": ["SESSDATA", "bili_jct"],
        },
        str(got),
    )


def check_info_edit() -> None:
    """A5:主页「复制info」弹窗——读全文(含标签行)、编辑后写回、标签同步、越界名拒绝。"""
    from jpsub import download

    tmp = Path(harness.scratch(prefix="webapp-info-"))
    try:
        h = build_home(tmp)
        work = tmp / "out" / "sm1.jpsub"
        work.mkdir(parents=True)
        info = work / "info.txt"
        info.write_text("标题: 原标题\n标签: A,B\n", encoding="utf-8")
        srv = srv_of(h)
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            got = json.loads(fetch(addr, "/info?name=sm1.jpsub")[2])
            check(
                "A5 /info 返回全文含标签行",
                got["ok"] and "标签: A,B" in got["text"],
                str(got)[:120],
            )

            new = "标题: 改后标题\n标签: C,D\n"
            saved = _post_json(addr, "/info-save", {"name": "sm1.jpsub", "text": new})
            check(
                "A5 /info-save 写回 info.txt",
                saved["ok"] and info.read_text(encoding="utf-8") == new,
                repr(info.read_text(encoding="utf-8")),
            )

            tags = json.loads(fetch(addr, "/tags?name=sm1.jpsub")[2])["tags"]
            check("A5 改标签行后 /tags 同步", tags == ["C", "D"], str(tags))

            # 保存时按程序根 glossary.txt 替换敏感词,只动原简介段与标签行,
            # 标题/原作者等源站原文不动;替换后的文本回传
            raw = (
                "原标题: 淫夢を語る\n"
                "原作者: 淫夢投稿者\n"
                "原简介: ホモの話\n"
                "标签: 淫夢,ホモ\n"
            )
            rep = _post_json(addr, "/info-save", {"name": "sm1.jpsub", "text": raw})
            on_disk = info.read_text(encoding="utf-8")
            check(
                "A5 /info-save 只替换原简介与标签里的敏感词",
                rep["ok"]
                and rep["replaced"]
                and "原标题: 淫夢を語る" in on_disk
                and "原作者: 淫夢投稿者" in on_disk
                and f"原简介: {download.glossary_sub('ホモの話')}" in on_disk
                and f"标签: {download.glossary_sub('淫夢,ホモ')}" in on_disk
                and rep["text"] == on_disk,
                on_disk,
            )

            bad = _post_json(addr, "/info-save", {"name": "../x", "text": "z"})
            check("A5 /info-save 拒绝越界名", bad["ok"] is False, str(bad))
            no = _post_json(addr, "/info-save", {"name": "nope", "text": "z"})
            check("A5 /info-save 无工作目录回 ok:false", no["ok"] is False, str(no))
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(TOOLS), action="append")
    args = ap.parse_args()
    names = args.only or sorted(TOOLS)

    check_sources()
    check_import_isolation()
    check_http(names)
    check_upload_routes()
    if not args.only or "edit" in names:
        check_idle_quit()
    check_home_upload_route()
    if not args.only or "edit" in names:
        check_request_semantics()
        check_edit_long_sents()
    if not args.only or "home" in names:
        check_home_jobs()
        check_home_inline_queue()
        check_home_job_labels()
        check_config_paths()
        check_info_edit()
        check_bili_login()
        check_api_config()

    total = PASSES + len(FAILS)
    print(f"\n通过 {PASSES} 项,失败 {len(FAILS)} 项(共 {total} 项)")
    if FAILS:
        for name in FAILS:
            print(f"  失败:{name}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
