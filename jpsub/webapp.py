"""本地网页工具的骨架:一份路由表 + 一个服务。

jpsub 的三个网页工具——主页(``home``)、打码选取器(``mask._Picker``)、译文调整器
(``edit._Editor``)——共用本模块的骨架:挑端口、开浏览器、``serve_forever``、空闲退出、
query/body 解析与响应写出。工具只提供路由表与业务方法。

依赖方向:``home / mask / edit → webapp → utils``。本模块不 import 任何具体工具模块。
"""

from __future__ import annotations

import json as _json
import queue
import re
import select
import threading
import time
import urllib.parse
import webbrowser
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import sse, webassets

# 请求体上限:本地工具最大的是 /upload-video 整段上传(浏览器一次发完),
# 给 512MB 足够覆盖单个视频;同时防止伪造的超大 Content-Length 让服务端阻塞读
MAX_BODY = 512 * 1024 * 1024

# 模板占位符:单遍替换(见 render_page)
_TOKEN = re.compile(r"@@[A-Z0-9_]+@@")
# 本机来源:Host 校验挡 DNS 重绑定,Origin 校验挡浏览器跨站 POST
_LOCAL_HOST = re.compile(r"^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$")
_LOCAL_ORIGIN = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$")


def render_page(page: str, mapping: dict) -> str:
    """@@TOKEN@@ 占位符单遍替换(不能用 %-formatting:CSS/JS 的 % 会冲突)。

    单遍替换:替换值里再出现 @@TOKEN@@ 不会被二次展开。先前逐项 ``str.replace``
    时,注入值里写 ``@@TITLE@@`` 就能把后续替换结果搬进自己的位置。
    """
    return _TOKEN.sub(lambda m: mapping.get(m.group(0), m.group(0)), page)


def js_json(obj) -> str:
    """把 JSON 数据安全地嵌进 ``<script>``(页面数据现在走 ``/api/boot``,这里是
    仍需要往脚本里注值时唯一允许的转义方式)。

    JSON 里的 ``<``/``>``/``&`` 与 U+2028/U+2029 一律转成 ``\\uXXXX``:否则
    字幕原文出现 ``</script>`` 时会提前闭合脚本标签,剩下的一半被当 HTML
    执行(实测可跑任意 JS)。
    """
    s = _json.dumps(obj, ensure_ascii=False)
    for ch, esc in (
        ("&", "\\u0026"),
        ("<", "\\u003c"),
        (">", "\\u003e"),
        ("\u2028", "\\u2028"),
        ("\u2029", "\\u2029"),
    ):
        s = s.replace(ch, esc)
    return s


def short_err(exc, limit: int = 240) -> str:
    """异常转给页面的短文案。

    ffmpeg/接口错误常是整屏英文,直接 alert 出来用户读不完也不知道该做什么:
    截断到首行 + 上限,并指向日志。
    """
    text = " ".join(str(exc).split())
    if not text:
        text = type(exc).__name__
    else:
        # 端点级的 except 普遍用 short_err 回页面,这里一并抹掉绝对路径(A4)
        text = _ABS_PATH.sub("<路径>", text)
    if len(text) > limit:
        # ffmpeg/HTTP 的结论通常在末尾,只截前 N 字会把 "No such file" / 401 丢掉
        text = (
            f"{text[:80]} … {text[-limit + 80 :]}…(详见 logs/ 下按日期命名的 home 日志)"
        )
    return text


# 绝对路径(POSIX 与 Windows,含 UNC)在给用户看的文案里一律抹成 <路径>
_ABS_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s:,)'\"]*)"  # C:\dir\file
    r"|(?:\\\\[^\s:,)'\"]+)"  # \\\\server\\share
    r"|(?:(?<![\w.])/[^\s:,)'\"]+)+"  # /home/u/file
)


def clean_text(exc: Exception | str, limit: int = 200) -> str:
    """异常/外部输出压成一行用户能读的文案:去绝对路径、截断。

    A4 的契约是"中文短原因、不含 traceback 与文件绝对路径堆栈":堆栈只进
    ``logs/home-YYYYMMDD.log``,浏览器上只留原因。
    """
    text = " ".join(str(exc).split()) or type(exc).__name__
    text = _ABS_PATH.sub("<路径>", text)
    if len(text) > limit:
        text = f"{text[:limit]}…"
    return text


def data_error(name: str, exc: Exception, *, hint: str = "") -> str:
    """数据文件读不出来时的中文原因:点明文件、给出下一步。

    ``/api/boot`` 与 ``GET /`` 的恢复页共用它,页面直接把这句话显示出来。
    """
    tail = f";{hint}" if hint else ""
    return f"{name} 读取失败({clean_text(exc, 120)}){tail}"


def broken_page(path, err: Exception, *, kind: str) -> str:
    """数据文件读不出来时的可读错误页。

    以前 GET / 直接把 JSONDecodeError 抛出去,浏览器只看到空白页(连接被掐断),
    用户不知道哪个文件坏了、怎么恢复。
    """
    esc = html_escape
    retry = '<p><a href="/" style="color:#8cf">已修好,重试</a></p>'
    if kind == "segments":
        help_html = """<ol>
<li>把 <code>.jpsub/backup/</code> 里日期最新的一份 <code>segments.json</code>
复制成上边这个文件名覆盖它</li>
<li>没有备份就删掉这个文件,回主页点「OCR」重新识别</li>
</ol>"""
    else:
        help_html = """<ol>
<li>把 <code>.jpsub/backup/</code> 里日期最新的一份复制成上边这个文件名覆盖它</li>
<li>没有备份就删掉这个文件,重新在画面上拖框打码</li>
</ol>"""
    return f"""<!doctype html><meta charset="utf-8"><title>数据文件读不出来</title>
<style>body{{font:15px/1.7 monospace;margin:40px;background:#1b1b1f;color:#ddd}}
code{{color:#fc6}}a{{color:#8cf}}</style>
<h2>数据文件读不出来</h2>
<p>文件:<code>{esc(path)}</code></p>
<p>原因:<code>{esc(err)}</code></p>
<h3>怎么恢复</h3>{help_html}{retry}"""


def html_escape(s) -> str:
    """文本节点的 HTML 转义(文件名/目录名进 ``<title>``、``<h3>`` 等位置)。"""
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


class IdleQuit:
    """页面关闭即退出:pagehide 发 /quit 后调 on_quit,超时窗口内无新请求才 shutdown
    (排除刷新误触);骨架在每个请求分发前调 touch()。"""

    def __init__(self, timeout: float = 1.5):
        self.timeout = timeout
        self._last = time.time()
        self.srv = None  # 服务起来后再绑
        # 页面开着时还连着 SSE:关页产生的 /quit 要等到"连接也没了"才真的退出
        self.hub_getter = None

    def reloaded_since(self, since: float) -> bool:
        """since 之后有没有页面重新连上 SSE(=页面是刷新/重载,不是关掉)。"""
        hub = self.hub_getter() if self.hub_getter else None
        return bool(hub and hub.last_subscribe() > since)

    def touch(self) -> None:
        self._last = time.time()

    def on_quit(self, *, page_gone: bool = False) -> None:
        """页面要求退出:等最后一次请求过去(排除刷新误触),带截止时间。

        ``page_gone=True``(来自 pagehide:可能是关页,也可能是刷新/页内重载)时,
        只要这之后(留一个 timeout 宽限,beacon 可能晚到)有新页面连上 SSE 就取消退出
        ——刷新/重载会立刻重连,于是不会被误退;
        真的关掉页面时没有新连接,照常退出。用户点「退出」按钮(``page_gone=False``)
        不受此限制,页面开着也能退。

        先前只检查一次,页面只要还有 1s 心跳(edit 的 /ping)就永远命中"刚有请求",
        退出按钮形同虚设;现在每 0.2s 复查,最多等 4 个 timeout。
        """
        asked_at = time.time()
        deadline = asked_at + self.timeout * 4

        def _check() -> None:
            if self.srv is None:
                return
            # 宽限一个 timeout:浏览器的 sendBeacon 可能被延后到新页面连上 SSE 之后才到,
            # 只比时间点会误判成"关页"(实测 Chrome 上 beacon 可晚几百毫秒)
            if page_gone and self.reloaded_since(asked_at - self.timeout):
                return  # 页面重载回来了(新连接):这不是关页,取消退出
            if time.time() - self._last > self.timeout:
                self.srv.shutdown()
            elif time.time() < deadline:
                threading.Timer(0.2, _check).start()

        threading.Timer(self.timeout, _check).start()


#: ``POST /quit`` 允许的来源:button=页面上的退出按钮,pagehide=页面卸载 beacon
QUIT_SOURCES = ("button", "pagehide")


def quit_source(req: Request) -> str | None:
    """解析 ``/quit`` 的 ``{"from": ...}``;不合法时已回 ok:false 并返回 None。

    统一契约:动作在路径、数据在 JSON body —— 页面卸载用 ``sendBeacon`` 发 Blob
    JSON,不再用 ``?from=`` 这种 query 传值(query 只留给 ``/events?ch=``,
    因为 EventSource 不允许带 body)。
    """
    try:
        body = req.json() if req.body else {}
    except ValueError:
        req.send_json({"ok": False, "err": "请求体不是合法 JSON"})
        return None
    src = str(body.get("from", "")).strip()
    if src not in QUIT_SOURCES:
        req.send_json({"ok": False, "err": "缺少退出来源(from=button 或 pagehide)"})
        return None
    return src


@dataclass(frozen=True)
class Route:
    """一个端点。``prefix=True`` 时按「原始 path(含 query)前缀」匹配,与既有
    ``self.path.startswith("/frame?")`` 语义一致;否则按不含 query 的路径精确匹配。"""

    method: str
    path: str
    handler: Callable[[Request], None]
    prefix: bool = False


class Request:
    """一次请求:解析好的路径/查询 + 惰性读取的请求体 + 响应方法。

    ``body`` 首次访问时才读 ``rfile``:上传接口需要分块流式写盘时,直接读
    ``req.http.rfile`` 与 ``req.header("Content-Length")``,不触发整体读入。
    """

    def __init__(
        self,
        app,
        http,
        raw: str,
        path: str,
        query: dict,
        body: bytes | None = None,
        server: App | None = None,
    ):
        self.app = app  # 所属工具的状态对象(home/mask/edit 的实例)
        self.server = server  # 骨架本身(App):SSE 频道、空闲退出等挂在它上面
        self.http = http
        self.raw = raw  # 原始 path,含 query
        self.path = path  # 不含 query
        self.query = query
        self._body = body

    # ---- 请求 ----

    @property
    def body(self) -> bytes:
        if self._body is None:
            # Content-Length 可能是非数字/负数(手工请求、代理改写):int() 会抛异常
            # 逃出路由、连接被直接掐断;负数会让 read() 读走全部剩余数据
            try:
                n = int(self.http.headers.get("Content-Length") or 0)
            except TypeError, ValueError:
                n = 0
            if n < 0 or n > MAX_BODY:
                # 负数会让 read() 读走全部剩余数据;超过上限的声明长度不该静默截断
                # (截断后业务层拿到半截 JSON,报错更难懂),直接当空体由各 handler 拒绝
                n = 0
            self._body = self.http.rfile.read(n) if n else b""
        return self._body

    def q(self, name: str, default: str = "") -> str:
        """查询参数的单值取值(缺省返回 default)。"""
        vals = self.query.get(name)
        return vals[0] if vals else default

    def header(self, name: str, default: str = "") -> str:
        return self.http.headers.get(name) or default

    def json(self) -> dict:
        """请求体按 JSON 解析(空体同样抛 ValueError)。

        与改动前各处理函数里直接 ``json.loads(body)`` 的语义一致;需要容忍空体的
        调用方自己写 ``req.json() if req.body else {}``。
        """
        data = _json.loads(self.body)
        return data if isinstance(data, dict) else {}

    # ---- 响应 ----

    def bytes(self, data: bytes, ctype: str) -> None:
        self.http.send_response(200)
        self.http.send_header("Content-Type", ctype)
        self.http.send_header("Content-Length", str(len(data)))
        self.http.end_headers()
        try:
            self.http.wfile.write(data)
        except Exception:  # noqa: BLE001  页面刷新/关闭会中断连接
            return

    def page(self, html: str) -> None:
        self.bytes(html.encode(), "text/html; charset=utf-8")

    def send_json(self, obj) -> None:
        self.bytes(_json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def error(self, code: int) -> None:
        self.http.send_error(code)

    def video(self, fp: Path) -> None:
        """带 Range 的视频流式响应(供 <video> 元素 seek 取帧)。
        开放区间一次性发完余量(浏览器读够会自行断连);支持 Range 使 seek 不用从头传。
        不要限小块:小块会让浏览器缓冲一放完就断流重连,播放卡顿且频繁重试。"""
        size = fp.stat().st_size
        start, end, code = 0, size - 1, 200
        rng = self.header("Range")
        if rng.startswith("bytes="):
            a, _, b = rng.partition("=")[2].partition("-")
            if a or b:
                start = int(a) if a else 0
                end = min(int(b), size - 1) if b else size - 1
                code = 206
        self.http.send_response(code)
        self.http.send_header("Content-Type", "video/mp4")
        self.http.send_header("Accept-Ranges", "bytes")
        if code == 206:
            self.http.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.http.send_header("Content-Length", str(end - start + 1))
        self.http.end_headers()
        with fp.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 16, left))
                if not chunk:
                    break
                try:
                    self.http.wfile.write(chunk)
                except Exception:  # noqa: BLE001  拖动时浏览器会中断连接
                    return
                left -= len(chunk)


def handle_static(req: Request) -> None:
    """``GET /web/<file>``:前端静态资源(限定在 ``jpsub/web/`` 目录内)。

    白名单交给 :mod:`jpsub.webassets`:非法名字/未知扩展名 404,读不到文件也 404,
    不回退内联副本。每次请求都重新读盘,改前端后刷新即生效,无需重启程序。
    """
    name = req.path[len("/web/") :]
    if not webassets.serveable(name):  # 模板(.html)不直接对外
        req.error(404)
        return
    try:
        data = webassets.read_bytes(name)
    except ValueError, FileNotFoundError:
        req.error(404)
        return
    req.bytes(data, webassets.ctype(name))


def handle_events(req: Request) -> None:
    """``GET /events?ch=<channel>``:SSE 状态推送。

    连接建立后先发一帧当前快照(``Channel.subscribe`` 会补发),之后由业务代码在
    状态变化时推送。连接空闲 ``KEEPALIVE`` 秒发一个注释帧,并在同一循环里检查
    客户端是否已断开(关页/刷新) —— 断开就退订,空闲退出才能照常在关页后生效。
    """
    # 路由按前缀注册(精确匹配会把 ?ch= 算进路径),这里再确认路径本身没被拼错:
    # 否则 /eventsX 也会开一条永不推送的流,前端写错地址时表现为"连接正常但没数据"
    if req.path != "/events":
        req.error(404)
        return
    hub = req.server.hub if req.server is not None else req.app.hub
    name = req.q("ch", "")[:32] or "state"
    ch = hub.channel(name)
    q = hub.subscribe(name)
    try:
        req.http.send_response(200)
        req.http.send_header("Content-Type", "text/event-stream; charset=utf-8")
        req.http.send_header("Cache-Control", "no-store")
        req.http.send_header("X-Accel-Buffering", "no")
        req.http.end_headers()
        wfile = req.http.wfile
        wfile.write(b": connected\n\n")
        wfile.flush()
        while not hub.closed.is_set():
            try:
                data = q.get(timeout=sse.KEEPALIVE)
            except queue.Empty:
                # 没数据也发注释帧;顺便在这里发现客户端已经走了
                if _peer_gone(req):
                    break
                wfile.write(b": keepalive\n\n")
                wfile.flush()
                continue
            wfile.write(f"data: {data}\n\n".encode())
            wfile.flush()
    except BrokenPipeError, ConnectionResetError, OSError:
        pass
    finally:
        ch.unsubscribe(q)


def _peer_gone(req: Request) -> bool:
    """客户端是否已断开:有可读数据时读到 EOF 就是断开。"""
    try:
        r, _, _ = select.select([req.http.rfile], [], [], 0)
    except OSError, ValueError:
        return True
    if not r:
        return False
    try:
        return not req.http.rfile.read(1)
    except OSError, ValueError:
        return True


class App:
    """一个本地网页工具:路由表 + HTTP 服务 + 生命周期。

    ``owner`` 是工具自己的状态对象,路由处理函数通过 ``req.app`` 拿到它。
    ``idle=True`` 时接入空闲退出(无请求超过 ``idle_timeout`` 秒即 shutdown)。
    """

    def __init__(
        self,
        owner: object,
        routes: Iterable[Route],
        *,
        ports: Sequence[int] = range(8775, 8785),
        idle: bool = False,
        idle_timeout: float = 1.5,
        on_error: Callable[[Request, Exception], None] | None = None,
    ):
        self.owner = owner
        self.on_error = on_error
        self.hub = sse.Hub()
        self.routes = (
            *routes,
            Route("GET", "/web/", handle_static, prefix=True),
            Route("GET", "/events", handle_events, prefix=True),
        )
        self.idle = IdleQuit(idle_timeout) if idle else None
        self.srv = self._bind(ports)
        if self.idle is not None:
            self.idle.srv = self.srv
            self.idle.hub_getter = lambda: self.hub

    # ---- 服务 ----

    def _report(self, req: Request, exc: Exception) -> None:
        """路由异常兜底。没配 on_error 的 App 也回 JSON 错误而不是掐断连接:

        之前直接 raise 出去,浏览器只看到 RemoteDisconnected / fetch 报
        "Unexpected end of JSON input",真实原因(往往是一句带上下文的
        ValueError)完全丢失。GET 仍按需交给 stdlib 打 traceback。
        """
        if self.on_error is not None:
            self.on_error(req, exc)
            return
        if req.http.command == "POST":
            try:
                req.send_json({"ok": False, "err": clean_text(exc)})
                return
            except Exception:  # noqa: BLE001  响应已发出/已断开
                return
        raise exc

    def _bind(self, ports: Sequence[int]) -> ThreadingHTTPServer:
        handler_cls = _handler_class(self)
        for port in ports:
            try:
                return ThreadingHTTPServer(("127.0.0.1", port), handler_cls)
            except OSError:
                continue
        raise SystemExit(f"错误:{ports[0]}~{ports[-1]} 端口都被占用")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.srv.server_address[1]}/"

    def serve_forever(self) -> None:
        try:
            self.srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.hub.close()  # 让 SSE 处理线程立刻退出,不留挂着长连接

    def shutdown(self) -> None:
        self.hub.close()
        self.srv.shutdown()
        self.srv.server_close()

    # ---- 分发 ----

    def _guard(self, http: BaseHTTPRequestHandler) -> bool:
        """挡住浏览器跨站与 DNS 重绑定:Host 必须指向本机,POST 的 Origin 必须本机。

        没有这层时,用户浏览的任意网页都能用「简单请求」(no-cors + text/plain)
        POST 到 127.0.0.1:<port>/del 之类端点 —— 服务端不看 Content-Type,浏览器
        也就免了预检,等于任意网站可删工作目录、覆盖成品、改 .env、杀进程。
        缺 Host/Origin 的请求(命令行、验收脚本、本机 curl)照旧放行。
        """
        host = (http.headers.get("Host") or "").strip().lower()
        if host and not _LOCAL_HOST.match(host):
            http.send_error(403, "forbidden host")
            return False
        if http.command == "POST":
            if (
                http.headers.get("Sec-Fetch-Site") or ""
            ).strip().lower() == "cross-site":
                http.send_error(403, "cross-site request")
                return False
            origin = (http.headers.get("Origin") or "").strip().lower()
            # 必须与本服务的 Host 完全同源(协议+主机+端口):只比主机名时,
            # 本机别的前端(dev server 等)托管的页面照样能驱动 GUI
            if origin and (not host or origin != f"http://{host}"):
                http.send_error(403, "forbidden origin")
                return False
        return True

    def handle(self, http: BaseHTTPRequestHandler) -> None:
        if not self._guard(http):
            return
        raw = http.path
        parsed = urllib.parse.urlparse(raw)
        req = Request(
            app=self.owner,
            http=http,
            raw=raw,
            path=parsed.path,
            query=urllib.parse.parse_qs(parsed.query),
            server=self,
        )
        if self.idle is not None:
            self.idle.touch()
        for route in self.routes:
            if route.method != http.command:
                continue
            if route.prefix:
                matched = raw.startswith(route.path)
            else:
                # 精确匹配按原始 path(含 query)比较:与改动前 self.path == "/x" 一致,
                # 带 query 的请求不会命中精确端点
                matched = raw == route.path
            if matched:
                try:
                    route.handler(req)
                except Exception as exc:  # noqa: BLE001 - 路由异常统一转成 {ok: false} 响应
                    self._report(req, exc)
                return
        req.error(404)


def _handler_class(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # 静默访问日志
            pass

        def do_GET(self):
            app.handle(self)

        def do_POST(self):
            app.handle(self)

    return Handler


def serve(
    app: App,
    banner: str,
    *,
    open_delay: float = 0.3,
    on_exit: Callable[[], None] | None = None,
) -> None:
    """三个工具共用的启动入口:打印地址、延迟打开浏览器、跑服务、退出时回调。"""
    url = app.url
    threading.Timer(open_delay, lambda: webbrowser.open(url)).start()
    print(banner.format(url=url))
    try:
        app.serve_forever()
    finally:
        if on_exit is not None:
            on_exit()
