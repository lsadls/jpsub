"""本地网页工具的骨架:一份路由表 + 一个服务。

jpsub 的三个网页工具——主页(``home``)、打码选取器(``mask._Picker``)、译文调整器
(``edit._Editor``)——共用本模块的骨架:挑端口、开浏览器、``serve_forever``、空闲退出、
query/body 解析与响应写出。工具只提供路由表与业务方法。

依赖方向:``home / mask / edit → webapp → utils``。本模块不 import 任何具体工具模块。
"""

from __future__ import annotations

import json as _json
import threading
import time
import urllib.parse
import webbrowser
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def render_page(page: str, mapping: dict) -> str:
    """@@TOKEN@@ 占位符替换(不能用 %-formatting:CSS/JS 的 % 会冲突)。"""
    for key, val in mapping.items():
        page = page.replace(key, val)
    return page


class IdleQuit:
    """页面关闭即退出:pagehide 发 /quit 后调 on_quit,超时窗口内无新请求才 shutdown
    (排除刷新误触);骨架在每个请求分发前调 touch()。"""

    def __init__(self, timeout: float = 1.5):
        self.timeout = timeout
        self._last = time.time()
        self.srv = None  # 服务起来后再绑

    def touch(self) -> None:
        self._last = time.time()

    def on_quit(self) -> None:
        threading.Timer(2.0, self._check).start()

    def _check(self) -> None:
        if self.srv is not None and time.time() - self._last > self.timeout:
            self.srv.shutdown()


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

    def __init__(self, app, http, raw: str, path: str, query: dict, body: bytes | None = None):
        self.app = app  # 所属工具的状态对象(home/mask/edit 的实例)
        self.http = http
        self.raw = raw  # 原始 path,含 query
        self.path = path  # 不含 query
        self.query = query
        self._body = body

    # ---- 请求 ----

    @property
    def body(self) -> bytes:
        if self._body is None:
            length = self.http.headers.get("Content-Length")
            self._body = self.http.rfile.read(int(length)) if length else b""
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
        self.routes = tuple(routes)
        self.idle = IdleQuit(idle_timeout) if idle else None
        self.srv = self._bind(ports)
        if self.idle is not None:
            self.idle.srv = self.srv

    # ---- 服务 ----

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

    def shutdown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    # ---- 分发 ----

    def handle(self, http: BaseHTTPRequestHandler) -> None:
        raw = http.path
        parsed = urllib.parse.urlparse(raw)
        req = Request(
            app=self.owner,
            http=http,
            raw=raw,
            path=parsed.path,
            query=urllib.parse.parse_qs(parsed.query),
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
                except Exception as exc:
                    if self.on_error is None:
                        raise
                    self.on_error(req, exc)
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
