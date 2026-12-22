"""端点协议验收:显式任务端点、静态资源、/api/boot、SSE 推送、错误契约。

前端拆分与协议改造后,页面对服务端的全部要求集中在这几件事上:

1. ``GET /web/<file>`` 提供 ``jpsub/web/`` 里的静态资源(类型正确、模板不对外、穿越被拒);
2. ``GET /api/boot`` 一次给出页面初始数据;
3. ``POST /job/<action>`` 用**具名字段**启动任务(不再有 ``sub``+``flags[]``);
4. 状态由 ``GET /events?ch=<通道>`` 推送(SSE),旧轮询端点已删除;
5. 失败一律 ``{"ok": false, "err": "<中文原因>"}``,不含 traceback。

用法:``.venv/bin/python tests/verify_webapi.py``
"""

from __future__ import annotations

import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

sys.path.insert(0, str(Path(__file__).resolve().parent))

import verify_webapp as V
import webkit

from jpsub import sse as _sse

# 验收里把 SSE 心跳压到 0.2s:断开的连接要等一个心跳周期才被清掉,默认 5s 太慢
_sse.KEEPALIVE = 0.2

PASSES = 0
FAILS: list[str] = []

# 验收只看空闲退出的行为,不等默认 1.5s 窗口:把阈值压到 IDLE 秒。
# 「过了窗口仍该活着」这类断言必须真等过窗口,时长从这里派生,不写裸数字
IDLE = 0.4


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASSES
    if cond:
        PASSES += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def _get(addr: str, path: str) -> tuple[int, str, bytes]:
    try:
        with urllib.request.urlopen(addr + path, timeout=15) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def _wait_stopped(addr: str, cap: float = 3.0) -> bool:
    """轮询 TCP 端口直到服务停止(替代固定 sleep 等 idle 退出)。

    不能打 HTTP /ping:请求本身会刷新空闲计时,越探越不退出。
    """
    port = int(addr.rsplit(":", 1)[1])
    end = time.time() + cap
    while time.time() < end:
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.05)
    return False


class Server:
    """起一个工具的服务,退出时收干净。"""

    def __init__(self, build, kind: str):
        self.tmp = Path(harness.scratch(prefix=f"webapi-{kind}-"))
        self.tool = build(self.tmp)
        self.srv = V.srv_of(self.tool)
        idle = getattr(self.tool, "idle", None)
        if idle is not None:
            idle.timeout = IDLE
        self.addr = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.thread = threading.Thread(
            target=lambda: self.srv.serve_forever(poll_interval=0.05), daemon=True
        )
        self.thread.start()

    def close(self) -> None:
        try:
            self.srv.shutdown()
            self.srv.server_close()
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------- 静态资源


def check_static() -> None:
    with Server(V.build_home, "static") as s:
        for name, want in (("home.js", "javascript"), ("home.css", "text/css")):
            status, ctype, body = _get(s.addr, f"/web/{name}")
            check(f"A2 /web/{name} 200", status == 200, str(status))
            check(f"A2 /web/{name} 类型", want in ctype, ctype)
            # 端点吐出的必须是磁盘上那份资源(不是空壳/占位)
            disk = (ROOT / "jpsub" / "web" / name).read_bytes()
            check(
                f"A2 /web/{name} 与磁盘资源一致",
                body == disk,
                f"{len(body)} 字节 vs 磁盘 {len(disk)} 字节",
            )
        # 模板本身不对外(否则占位符 @@TITLE@@ 会漏给浏览器)
        check("A2 模板不对外", _get(s.addr, "/web/home.html")[0] == 404)
        check("A2 未知资源 404", _get(s.addr, "/web/nope.js")[0] == 404)
        # SSE 路由按前缀注册(为了接受 ?ch=),但拼错的路径不能开一条永不推送的流
        check("A5 /eventsX 不开流", _get(s.addr, "/eventsX?ch=apply")[0] == 404)
        check(
            "A6 /web/../ 穿越被拒",
            _get(s.addr, "/web/../jpsub/home.py")[0] in (403, 404),
        )
        check(
            "A6 /web/%2e%2e 穿越被拒",
            _get(s.addr, "/web/%2e%2e/jpsub/home.py")[0] in (403, 404),
        )


# ---------------------------------------------------------------- /api/boot


def check_boot() -> None:
    with Server(V.build_mask, "bootmask") as s:
        import json

        data = json.loads(_get(s.addr, "/api/boot")[2])
        check("A2 mask boot ok", data.get("ok") is True, str(data)[:120])
        check(
            "A2 mask boot 带尺寸与条目",
            {"w", "h", "dur", "masks", "title"} <= set(data),
            str(sorted(data)),
        )
        check(
            "A2 mask boot 尺寸为正",
            data.get("w", 0) > 0 and data.get("h", 0) > 0,
            str(data),
        )

    with Server(V.build_edit, "bootedit") as s:
        import json

        data = json.loads(_get(s.addr, "/api/boot")[2])
        check("A2 edit boot ok", data.get("ok") is True, str(data)[:120])
        check(
            "A2 edit boot 带行与样式",
            {"rows", "style", "hasVid", "rate", "long", "dur", "screens"} <= set(data),
            str(sorted(data)),
        )
        check("A2 edit boot 行是列表", isinstance(data.get("rows"), list))
        # 长文模式按屏折叠显示:屏区间直接取 screens.json;拆没拆句看屏结构
        from jpsub import handoff
        from jpsub.segment import Segment

        wd = s.tool.work
        check(
            "A2 edit boot 普通产物每段一屏且未拆句",
            data.get("screens")
            == [
                {"start": 0.0, "end": 1.5},
                {"start": 1.5, "end": 3.0},
                {"start": 3.0, "end": 5.0},
            ]
            and data.get("long") is False,
            f"{data.get('screens')} long={data.get('long')}",
        )
        wd.write_screens([handoff.Screen(0.0, 3.0, [Segment(0.0, 1.5, "x")])])
        got = json.loads(_get(s.addr, "/api/boot")[2]).get("screens")
        check(
            "A2 edit boot 屏区间取 screens.json",
            got == [{"start": 0.0, "end": 3.0}],
            str(got),
        )
        wd.write_screens(
            [
                handoff.Screen(
                    0.0,
                    5.0,
                    [Segment(0.0, 1.5, "一"), Segment(1.5, 5.0, "二")],
                    text="一二",
                )
            ]
        )
        data2 = json.loads(_get(s.addr, "/api/boot")[2])
        check(
            "A2 edit boot 屏拆多句时 long 为真",
            data2.get("long") is True
            and data2.get("screens") == [{"start": 0.0, "end": 5.0}],
            str(data2)[:160],
        )

    with Server(V.build_home, "boothome") as s:
        import json

        data = json.loads(_get(s.addr, "/api/boot")[2])
        check(
            "A2 home boot ok",
            data.get("ok") is True and data.get("page") == "home",
            str(data),
        )


def check_boot_broken() -> None:
    """数据文件坏掉时 /api/boot 也要给中文原因(和 GET / 的恢复页同一口径)。"""
    import json

    with Server(V.build_mask, "bootbad") as s:
        s.tool.masks_path.write_text("{坏掉的 JSON", encoding="utf-8")
        data = json.loads(_get(s.addr, "/api/boot")[2])
        err = data.get("err", "")
        check("A4 坏数据 boot 返回 ok:false", data.get("ok") is False, str(data)[:120])
        check(
            "A4 坏数据 boot 文案是中文引导",
            "masks.json" in err and "读取失败" in err,
            err,
        )
        check("A4 坏数据 boot 不含绝对路径", str(s.tmp) not in err, err)
        check(
            "A4 坏数据 首页仍给恢复页",
            "怎么恢复" in _get(s.addr, "/")[2].decode("utf-8"),
        )

    with Server(V.build_edit, "bootbad2") as s:
        s.tool.work.screens.write_text('{"screens": [', encoding="utf-8")
        data = json.loads(_get(s.addr, "/api/boot")[2])
        err = data.get("err", "")
        check(
            "A4 坏 screens boot 文案是中文引导",
            "screens.json" in err and "读取失败" in err,
            err,
        )


# ---------------------------------------------------------------- 显式端点


def check_jobs() -> None:
    with Server(V.build_home, "jobs") as s:
        import json

        _status, _, body = _post(s.addr, "/job/run", {})
        got = json.loads(body)
        check(
            "A3 /job/run 缺视频给中文原因",
            got.get("ok") is False and "①" in got.get("err", ""),
            str(got),
        )

        got = json.loads(_post(s.addr, "/job/download", {})[2])
        check("A3 /job/download 缺 URL 给中文原因", got.get("ok") is False, str(got))

        got = json.loads(_post(s.addr, "/job/translate", {"name": "../../etc"})[2])
        check(
            "A3 /job/translate 目录不存在给引导",
            got.get("ok") is False and "②" in got.get("err", ""),
            str(got),
        )

        got = json.loads(
            _post(s.addr, "/job/download", {"url": "sm1", "only": "bogus"})[2]
        )
        check(
            "A3 未知下载方式被拒",
            got.get("ok") is False and "未知" in got.get("err", ""),
            str(got),
        )

        check(
            "A3 /cmd 已删除",
            _post(s.addr, "/cmd", {"sub": "run", "flags": []})[0] == 404,
        )
        check("A3 未知 action 404", _post(s.addr, "/job/nope", {})[0] == 404)
        # 错误响应不得泄露 traceback
        _, _, body = _post(s.addr, "/job/run", {})
        check(
            "A4 错误响应不含 traceback",
            b"Traceback" not in body,
            body[:120].decode("utf-8", "replace"),
        )


def _post(addr: str, path: str, payload: dict) -> tuple[int, str, bytes]:
    import json

    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        addr + path,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def check_names_with_ideographic_space() -> None:
    """名字里带全角空格的条目必须照原样当路径用。

    日文目录名常见「配達員　投稿者：…」这种全角空格(U+3000)分隔。它落在
    Python 的 ``\\s`` 里,一旦把字段当给人看的文案压成半角空格,路径就对不上,
    页面会误报「请先选中一个有工作目录的条目」。
    """
    import json

    name = "【同人】筋肉マンコの配達員　投稿者：ビルダー拓也_sm42034436"
    with Server(V.build_home, "wide-space") as s:
        work = s.tool.root / name / ".jpsub"  # 工作目录在主页根目录下
        work.mkdir(parents=True, exist_ok=True)
        spawned: list[str] = []
        s.tool.spawn = lambda desc, cmd, label="", kind="long", show=False: (
            spawned.append(label) or 0
        )
        got = json.loads(_post(s.addr, "/job/edit", {"name": name, "label": "编辑"})[2])
        check("A3 全角空格目录能识别为工作目录", got.get("ok") is True, str(got)[:160])
        check("A3 全角空格目录真的启动了任务", bool(spawned), str(spawned))
        # 名字被改写(半角空格)时必须仍然报"没有工作目录",不能静默跑到别的目录
        broken = name.replace("\u3000", " ")
        got2 = json.loads(
            _post(s.addr, "/job/edit", {"name": broken, "label": "编辑"})[2]
        )
        check(
            "A3 半角空格名字被当成不存在的目录",
            got2.get("ok") is False,
            str(got2)[:160],
        )


def check_query_policy() -> None:
    """POST 的数据必须在 JSON body 里:只有白名单端点可以用 query。

    用户要求「统一化」后,前端如果把字段拼进 URL(或服务端 POST 路由需要前缀匹配才
    能收 query),就是回归。唯一允许的是 ``POST /upload-video?name=`` —— 它的 body
    是文件字节本身,元数据没地方放。
    """
    import json
    import pathlib
    import re as _re

    from jpsub import edit as edit_mod
    from jpsub import home as home_mod
    from jpsub import mask as mask_mod

    allowed = {"/upload-video"}
    prefix_posts: set[str] = set()
    for mod in (home_mod, edit_mod, mask_mod):
        src = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        for path, rest in _re.findall(r'Route\("POST", "([^"]+)"([^)]*)\)', src):
            if "prefix=True" in rest:
                prefix_posts.add(path)
    check(
        "A3 带 query 的 POST 路由只有白名单",
        prefix_posts <= allowed,
        f"多出来的:{sorted(prefix_posts - allowed)}",
    )

    # 前端:POST 的 URL 带 query 的,也只允许白名单(GET 的筛选参数不受限)
    bad: list[str] = []
    web_dir = pathlib.Path(home_mod.__file__).parent / "web"
    for js_path in sorted(web_dir.glob("*.js")):
        text = js_path.read_text(encoding="utf-8")
        urls = [u for u in _re.findall(r"""open\('POST','([^']+)'""", text) if "?" in u]
        urls += _re.findall(r"""[^a-z]post\('(/[^']*\?[^']*)'""", text)
        urls += _re.findall(r"""beacon\('(/[^']*\?[^']*)'""", text)
        for url in urls:
            if url.split("?")[0] not in allowed:
                bad.append(f"{js_path.name}:{url}")
    check("A3 前端 POST 的数据不走 query", not bad, str(bad)[:200])

    # 白名单端点本身要真的从 query 取 name,否则白名单是空设。
    # 断言必须锚定"名字被读到了":给了 a.txt 就不该走"缺少文件名"分支,而应回
    # "不是视频文件:a.txt"(把 query 里的名字回显出来)。
    with Server(V.build_home, "query-policy") as s:
        got = json.loads(_post(s.addr, "/upload-video?name=a.txt", {})[2])
        err = str(got.get("err", ""))
        check(
            "A3 /upload-video 从 query 取文件名",
            "a.txt" in err and "缺少文件名" not in err,
            str(got)[:120],
        )
        got2 = json.loads(_post(s.addr, "/upload-video", {})[2])
        check(
            "A3 /upload-video 缺 name 时才报缺少文件名",
            "缺少文件名" in str(got2.get("err", "")),
            str(got2)[:120],
        )


# ---------------------------------------------------------------- SSE


def check_sse() -> None:

    with Server(V.build_mask, "sse") as s:
        first = webkit.sse_frame(s.addr, "apply")
        check("A5 apply 首帧带序号", isinstance(first.get("seq"), int), str(first))
        # 状态变化要推到已连接的客户端
        req = urllib.request.Request(
            s.addr + "/events?ch=apply", headers={"Accept": "text/event-stream"}
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            check(
                "A5 事件流类型正确",
                "text/event-stream" in r.headers.get("Content-Type", ""),
                r.headers.get("Content-Type", ""),
            )
            _read_first_data(r)  # 首帧
            s.tool.set_apply("推送测试")
            frame = _read_first_data(r, timeout=5)
            check(
                "A5 状态变化被推送",
                frame is not None and frame.get("msg") == "推送测试",
                str(frame),
            )

    with Server(V.build_home, "ssejobs") as s:
        snap = webkit.sse_frame(s.addr, "jobs")
        check("A5 jobs 通道首帧是快照", "jobs" in snap and "n" in snap, str(snap)[:120])

    # 旧轮询端点必须已删除
    with Server(V.build_mask, "gone") as s:
        for path in ("/apply-status", "/detect-status"):
            check(f"A5 {path} 已删除", _get(s.addr, path)[0] == 404)
    with Server(V.build_edit, "goneedit") as s:
        check("A5 /trstatus 已删除", _get(s.addr, "/trstatus")[0] == 404)
    with Server(V.build_home, "gonehome") as s:
        check("A5 /jobs 已删除", _get(s.addr, "/jobs")[0] == 404)


def _read_first_data(r, timeout: float = 8.0) -> dict | None:
    """从已打开的 SSE 响应里读下一条 data 帧。"""
    import json

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        line = r.readline()
        if not line:
            return None
        text = line.decode("utf-8", "replace").strip()
        if text.startswith("data:"):
            return json.loads(text[len("data:") :].strip())
    return None


# ---------------------------------------------------------------- 前后端路径一致


def check_frontend_paths() -> None:
    """前端请求的每个路径都必须在服务端路由表里。

    这正是上一轮漏掉的回归:页面订阅 ``/events``、服务端只注册 ``/api/events``,
    端到端直接 404,而所有"直连服务端"的测试照样全绿。这里改为拿页面脚本文本里
    出现过的路径去对路由表。
    """
    import re

    pages = (("home", V.build_home), ("edit", V.build_edit), ("mask", V.build_mask))
    for name, build in pages:
        with Server(build, f"paths-{name}") as s:
            # 路由里的 '/crop-meta?' 表示"路径前缀,后面可带 query"
            routes = [
                (r.path.rstrip("?"), r.prefix, r.method) for r in s.tool.app.routes
            ]
            html = _get(s.addr, "/")[2].decode("utf-8", "replace")
            refs = re.findall(r'<script src="/web/([^"]+)"', html)
            js = "\n".join(
                _get(s.addr, f"/web/{r}")[2].decode("utf-8", "replace") for r in refs
            )
            used = set()
            for pat in (
                r"""(?:post|getJSON)\(\s*['"]([^'"]+)['"]""",
                r"""fetch\(\s*['"](/[^'"]*)['"]""",
                r"""/job/'\s*\+""",
            ):
                for m in re.finditer(pat, js):
                    used.add(m.group(1) if m.groups() else "/job/")
            # EventSource 的地址必须是**精确**注册的端点:路由大多是前缀匹配,
            # 用前缀规则比对会让 '/eventsX' 这种拼错也蒙过去
            exact = {
                m.group(1).split("?")[0]
                for m in re.finditer(r"""EventSource\(\s*['"]([^'"?]+)""", js)
            }
            check(f"A5 {name} 前端有请求路径", bool(used), str(sorted(used))[:200])
            missing = []
            for path in sorted(used):
                base = path.split("?")[0]
                if base.endswith("/"):  # 动态拼接,如 '/job/' + action
                    hit = any(rp.startswith(base) for rp, _p, _m in routes)
                    hit = hit or any(
                        base.startswith(rp) for rp, pfx, _m in routes if pfx
                    )
                else:
                    hit = any(
                        (pfx and base.startswith(rp)) or (not pfx and base == rp)
                        for rp, pfx, _m in routes
                    )
                if not hit:
                    missing.append(base)
            for path in sorted(exact):
                if not any(rp == path for rp, _pfx, _m in routes):
                    missing.append(f"{path}(SSE 需精确匹配)")
            check(f"A5 {name} 前端路径都在路由表里", not missing, f"未注册:{missing}")
            # 反向:SSE 通道路径前端必须真的用到
            if name != "home":  # home 用 ticker 通道 jobs,同样走 subscribe
                check(f"A5 {name} 用 subscribe 订阅", "subscribe('" in js, "")
            else:
                check("A5 home 用 subscribe 订阅", "subscribe('" in js, "")


# ---------------------------------------------------------------- 退出与连接清理


def check_stream_lifecycle() -> None:
    """SSE 连接不能把程序钉住:页面开着不退出,关掉后 /quit 能走完。"""
    s = Server(V.build_mask, "life")
    try:
        hub = s.tool.app.hub
        req = urllib.request.Request(
            s.addr + "/events?ch=apply", headers={"Accept": "text/event-stream"}
        )
        resp = urllib.request.urlopen(req, timeout=10)
        _read_first_data(resp)
        check("A8 有订阅者时记录连接", hub.subscribers() >= 1, str(hub.subscribers()))
        # 连接开着没有新请求,也不该自己退出(没有 /quit 就不退)
        time.sleep(IDLE * 2)  # 真等过空闲窗口,才能证明没自己退出
        check("A8 连接开着时程序不自己退出", _get(s.addr, "/ping")[0] == 200)
        resp.close()
        # 断开后订阅者要被清掉(否则线程与通道会一直累积)
        gone = False
        for _ in range(130):
            if hub.subscribers() == 0:
                gone = True
                break
            time.sleep(0.05)
        check("A8 断开后订阅者被移除", gone, str(hub.subscribers()))
    finally:
        s.close()

    # 关页后 /quit 仍能正常退出(idle 复查不被 SSE 挡住)
    with Server(V.build_edit, "quit") as s:
        _post(s.addr, "/quit", {"from": "button"})
        # 退出流程本来就是「等安静一个 timeout 再关」:轮询探活会把最后请求时间
        # 一直刷新(这正是防刷新误退的机制),所以这里静等而不是边等边探
        stopped = _wait_stopped(s.addr)
        check("A8 /quit 后服务停止", stopped)


def check_error_text() -> None:
    """给用户看的文案不出现绝对路径(POSIX/Windows)、traceback。"""
    from jpsub import webapp

    cases = {
        "POSIX 路径": "open /home/u/subs/screens.json failed",
        "Windows 路径": r"C:\Users\x\screens.json is not valid JSON",
        "标题含路径": "cannot read /mnt/w/share/dev/bbTrans/out.ass",
    }
    for label, text in cases.items():
        got = webapp.clean_text(Exception(text))
        check(f"A4 {label}被抹掉", "/" not in got and "C:" not in got, got)
    joined = webapp.data_error("masks.json", Exception("bad json at /tmp/a/masks.json"))
    check(
        "A4 数据错误文案是中文引导", joined.startswith("masks.json 读取失败("), joined
    )
    check("A4 数据错误文案不含绝对路径", "/tmp/a" not in joined, joined)
    long = webapp.clean_text(Exception("x" * 500))
    check("A4 过长文案被截断", len(long) <= 201 and long.endswith("…"), str(len(long)))


def check_error_fallback() -> None:
    """兜底异常(端点未捕获)与 short_err 的文案也不能带绝对路径。"""
    import json

    from jpsub import webapp

    with Server(V.build_home, "fallback") as s:
        secret = f"{s.tmp}/out/a.json"

        def boom(req):
            raise RuntimeError(f"读不到 {secret}")

        # 插在路由表最前面,模拟"端点里抛了没接住的异常"
        added = [webapp.Route("POST", "/boom", boom), *s.tool.app.routes]
        s.tool.app.routes = added
        got = json.loads(_post(s.addr, "/boom", {})[2])
        check("A4 兜底异常回 ok:false", got.get("ok") is False, str(got)[:120])
        check(
            "A4 兜底异常不含绝对路径",
            str(s.tmp) not in got.get("err", "") and "<路径>" in got.get("err", ""),
            got.get("err"),
        )
        got2 = webapp.short_err(Exception(f"ffmpeg 失败: {secret} 打不开"))
        check("A4 short_err 抹掉绝对路径", str(s.tmp) not in got2, got2)


def check_quit_semantics() -> None:
    """关页 beacon 带 from=pagehide:页面重载回来要取消退出,真关页才退。

    这是「续翻/重翻完成后页面自动重载 → 程序跟着退出」那个 bug 的服务端一半:
    重载会先发 pagehide beacon,新页面立刻重连 SSE,于是退出必须被取消。
    """
    import json

    def _open_stream(addr: str):
        resp = urllib.request.urlopen(
            urllib.request.Request(
                addr + "/events?ch=tr", headers={"Accept": "text/event-stream"}
            ),
            timeout=10,
        )
        _read_first_data(resp)
        return resp

    with Server(V.build_edit, "quit-reload") as s:
        old = _open_stream(s.addr)
        got = json.loads(_post(s.addr, "/quit", {"from": "pagehide"})[2])
        check("A8 关页 beacon 返回 ok", got.get("ok") is True, str(got)[:80])
        # 模拟重载:旧页关连接的同一瞬间新页连上来(浏览器的实际顺序)
        new = _open_stream(s.addr)
        old.close()
        time.sleep(IDLE * 2)  # 真等过空闲窗口(测试里窗口压到 IDLE 秒)
        alive = False
        try:
            alive = _get(s.addr, "/ping")[0] == 200
        except OSError:
            alive = False
        check("A8 页面重载连回来时不退出", alive)
        # 页面真的关掉:连接断了,之后再发 beacon(相当于新的关页)应当退出
        new.close()
        for _ in range(60):  # 等处理线程发现 EOF 退订
            if s.tool.app.hub.subscribers() == 0:
                break
            time.sleep(0.05)
        _post(s.addr, "/quit", {"from": "pagehide"})
        stopped = _wait_stopped(s.addr)
        check("A8 页面真关掉后 beacon 才退出", stopped)

    # 统一契约:动作在路径、数据在 JSON —— /quit 不再收 query,近邻路径也不算退出
    with Server(V.build_home, "quit-path") as s:
        for path in ("/quitxxx", "/quit?from=pagehide"):
            try:
                code = _post(s.addr, path, {"from": "button"})[0]
            except urllib.error.HTTPError as e:
                code = e.code
            check(f"A8 {path} 不算退出请求", code == 404, str(code))
        got = json.loads(_post(s.addr, "/quit", {})[2])
        check(
            "A8 /quit 缺 from 返回中文原因",
            got.get("ok") is False and "退出" in str(got.get("err", "")),
            str(got)[:120],
        )
        got2 = json.loads(_post(s.addr, "/quit", {"from": "bogus"})[2])
        check(
            "A8 /quit 非法 from 返回中文原因", got2.get("ok") is False, str(got2)[:120]
        )
        time.sleep(IDLE * 2)  # 真等过空闲窗口:非法 /quit 不该排上退出
        alive = False
        try:
            alive = _get(s.addr, "/ping")[0] == 200
        except OSError:
            alive = False
        check("A8 非法 /quit 之后程序仍在", alive)

    # beacon 可能晚于新页面的 SSE 连接到达:连接先、beacon 后也必须不算关页
    with Server(V.build_edit, "quit-late-beacon") as s:
        stream = _open_stream(s.addr)
        # 等 SSE 订阅登记完成(而不是猜一个 sleep):beacon 必须晚于连接到达
        for _ in range(100):
            if s.tool.app.hub.subscribers() >= 1:
                break
            time.sleep(0.02)
        check(
            "A8 晚到 beacon 用例:连接先登记",
            s.tool.app.hub.subscribers() >= 1,
            str(s.tool.app.hub.subscribers()),
        )
        _post(s.addr, "/quit", {"from": "pagehide"})
        time.sleep(IDLE * 2)
        alive = False
        try:
            alive = _get(s.addr, "/ping")[0] == 200
        except OSError:
            alive = False
        check("A8 beacon 晚于连接到达时不退出", alive)
        stream.close()

    # 显式退出按钮:页面还开着也必须退(不能被 SSE 挡住)
    with Server(V.build_edit, "quit-button") as s:
        resp = _open_stream(s.addr)
        _post(s.addr, "/quit", {"from": "button"})
        stopped = _wait_stopped(s.addr)
        check("A8 退出按钮在页面开着时也生效", stopped)
        resp.close()


# ---------------------------------------------------------------- 打包


def _build_wheel() -> tuple[Path | None, str]:
    """真实构建 wheel:package-data 写错时源码树里跑得好、装完就 404。"""
    import subprocess

    out = Path(harness.scratch(prefix="wheel-"))
    build_dir = ROOT / "build"
    had_build = build_dir.exists()  # 仓库里原本就有的话不能替用户删
    try:
        r = subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(out)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if r.returncode != 0:
            return None, (r.stderr or r.stdout).strip()[-300:]
        wheel = next(out.glob("*.whl"), None)
        return wheel, "" if wheel else "没有产出 .whl"
    except (OSError, subprocess.SubprocessError) as e:  # uv 不在或超时
        return None, f"{type(e).__name__}: {e}"
    finally:
        # setuptools 会在仓库根建 build/,属于测试产物:构建前没有就清掉
        if not had_build:
            shutil.rmtree(build_dir, ignore_errors=True)


def check_packaging() -> None:
    import subprocess
    import zipfile

    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    check(
        "A7 pyproject 声明前端资源",
        "web/*.js" in text and "web/*.html" in text,
        text[-200:],
    )

    if not shutil.which("uv"):  # 缺 uv 或缺网不该算回归
        print("[skip] 无 uv,跳过 wheel 构建检查")
        return
    wheel, why = _build_wheel()
    check("A7 能构建 wheel", wheel is not None, why)
    if wheel is not None:
        with zipfile.ZipFile(wheel) as z:
            names = {n for n in z.namelist() if "/web/" in n}
        want = {
            f"jpsub/web/{p.name}"
            for p in (ROOT / "jpsub" / "web").iterdir()
            if p.is_file()
        }
        check("A7 wheel 含全部前端资源", names == want, f"缺:{sorted(want - names)}")
        # 从解包目录(非源码树、非 cwd)导入并读资源
        extract = Path(harness.scratch(prefix="wheelx-"))
        with zipfile.ZipFile(wheel) as z:
            z.extractall(extract)
        elsewhere = Path(harness.scratch(prefix="wheelcwd-"))
        env = {**__import__("os").environ, "PYTHONPATH": str(extract)}
        r = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "from jpsub import webassets;"
                    "print(len(webassets.read_bytes('home.js')));"
                    "print(len(webassets.page('mask.html')))"
                ),
            ],
            cwd=elsewhere,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        check(
            "A7 安装目录下能读资源",
            r.returncode == 0 and r.stdout.count("\n") >= 2,
            (r.stderr or r.stdout).strip()[-300:],
        )
        for d in (extract, elsewhere):
            shutil.rmtree(d, ignore_errors=True)
    # 资源定位不依赖当前工作目录(安装后 cwd 不是源码树)
    import os

    from jpsub import webassets

    old = os.getcwd()
    os.chdir(tempfile.gettempdir())
    try:
        check("A7 换 cwd 后仍能读到资源", bool(webassets.read_bytes("home.js")))
        check("A7 缺失资源报明确错误", _missing_reports_path())
    finally:
        os.chdir(old)


def _missing_reports_path() -> bool:
    from jpsub import webassets

    try:
        webassets.read_bytes("nope.js")
    except FileNotFoundError as e:
        return "jpsub/web/nope.js" in str(e)
    return False


def main() -> int:
    check_static()
    check_boot()
    check_boot_broken()
    check_jobs()
    check_names_with_ideographic_space()
    check_sse()
    check_frontend_paths()
    check_query_policy()
    check_stream_lifecycle()
    check_quit_semantics()
    check_error_text()
    check_error_fallback()
    check_packaging()
    print(f"\n通过 {PASSES} 项,失败 {len(FAILS)} 项")
    for f in FAILS:
        print(f"  失败:{f}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
