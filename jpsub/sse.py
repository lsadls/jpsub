"""SSE(Server-Sent Events)通道:把「页面定时轮询」换成「服务端状态变化时推送」。

三个页面原来各自 ``setInterval`` 拉状态:

- 打码页 ``/apply-status`` 500ms、``/detect-status`` 1s
- 编辑页 ``/trstatus`` 1s
- 主页 ``/jobs`` 1.5s

轮询的问题不是慢半秒,而是**状态同时只能有一个显示**:页面自己写的提示
(保存失败、上传百分比)会被下一次轮询冲掉;而且空闲时也在发请求。改成推送后:

- 状态在源头变化时立刻发一帧,页面不需要定时器;
- 新连接立刻收到当前快照(``Channel.subscribe`` 会补发最后一帧),重连即恢复;
- 连接断开(关页/刷新)后订阅者立刻移除,空闲退出因此仍能在关页后照常触发。

每个工具一个 :class:`Hub`,通道名由业务自己定(``apply`` / ``detect`` / ``tr`` /
``jobs``)。推送必须带 ``seq``:同一段文案重复出现时(例如同段视频导出两次),
页面靠序号判断「这是新状态」,而不是比较文本。
"""

from __future__ import annotations

import json
import queue
import threading
import time
from collections.abc import Callable

#: 空闲多久发一次注释帧:防止浏览器/中间层把长时间没数据的连接当成死连接
KEEPALIVE = 5.0


class Channel:
    """一个通道:多个订阅者各自收一份;保留最后一帧供新订阅者补发。"""

    def __init__(self, name: str) -> None:
        self.name = name
        self._lock = threading.Lock()
        self._subs: list[queue.Queue[str]] = []
        self._last: str | None = None
        self._last_sub = 0.0  # 最近一次订阅时间:用来区分"页面重载回来"和"页面真的关掉"

    def publish(self, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            self._last = data
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(data)
            except queue.Full:  # 慢客户端:丢掉旧帧比阻塞发送方好
                pass

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=64)
        with self._lock:
            self._subs.append(q)
            self._last_sub = time.time()
            last = self._last
        if last is not None:
            try:
                q.put_nowait(last)  # 首帧:新连接直接拿到当前状态
            except queue.Full:
                pass
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            try:
                self._subs.remove(q)
            except ValueError:
                pass

    def last_sub(self) -> float:
        """最近一次订阅的时间(无订阅者为 0)。"""
        with self._lock:
            return self._last_sub

    def count(self) -> int:
        with self._lock:
            return len(self._subs)


class Hub:
    """按通道名分组的订阅中心(每个工具一个)。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: dict[str, Channel] = {}
        self.closed = threading.Event()
        self._tickers: dict[str, threading.Thread] = {}
        self._builders: dict[str, tuple[Callable[[], dict | None], float]] = {}

    def channel(self, name: str) -> Channel:
        with self._lock:
            ch = self._channels.get(name)
            if ch is None:
                ch = self._channels[name] = Channel(name)
            return ch

    def publish(self, name: str, payload: dict) -> None:
        self.channel(name).publish(payload)

    def subscribe(self, name: str) -> queue.Queue[str]:
        """订阅通道;需要定时算快照的通道在这里按需启动后台线程。"""
        ch = self.channel(name)
        q = ch.subscribe()  # 先登记订阅者:ticker 的第一轮就靠它判断"有人在看"
        if name in self._builders:
            self._start_ticker(name)
        return q

    def last_subscribe(self) -> float:
        """所有通道里最近一次订阅的时间(页面重新连上 SSE 的时刻)。"""
        with self._lock:
            chans = list(self._channels.values())
        return max((ch.last_sub() for ch in chans), default=0.0)

    def subscribers(self) -> int:
        with self._lock:
            chans = list(self._channels.values())
        return sum(ch.count() for ch in chans)

    def close(self) -> None:
        self.closed.set()

    # ---- 可选:需要「算一次快照才知道变没变」的通道(如任务列表) ----

    def ticker(
        self,
        name: str,
        build: Callable[[], dict | None],
        *,
        interval: float = 0.4,
    ) -> None:
        """注册「定时算快照,变了才推」的通道(如任务列表)。

        任务状态来自子进程 ``poll()``,没有可挂的变化事件;这里只登记快照构造函数,
        真正开线程是在第一个订阅者出现时(没人看就不算)。
        """
        self._builders[name] = (build, interval)

    def _start_ticker(self, name: str) -> None:
        with self._lock:
            t = self._tickers.get(name)
            if t is not None and t.is_alive():
                return
            build, interval = self._builders[name]
            ch = self._channels[name]

            def loop() -> None:
                last: str | None = None
                while not self.closed.is_set():
                    if ch.count() == 0:  # 没人订阅就退出,不空转
                        with self._lock:
                            self._tickers.pop(name, None)
                        return
                    payload = build()
                    if payload is not None:
                        data = json.dumps(payload, ensure_ascii=False, sort_keys=True)
                        if data != last:
                            last = data
                            ch.publish(payload)
                    self.closed.wait(interval)

            t = threading.Thread(target=loop, name=f"sse-tick-{name}", daemon=True)
            self._tickers[name] = t
        t.start()
