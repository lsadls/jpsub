"""验收脚本共用的小工具:读 SSE 首帧。

状态推送(``GET /events?ch=<通道>``)替代了原来的轮询端点
(``/jobs``、``/trstatus``、``/apply-status``、``/detect-status``)。测试要断言同样
的状态,就按真实客户端的方式连一次,读第一帧 ``data:`` 即可——服务端会给新连接
补发当前快照。
"""

from __future__ import annotations

import json
import urllib.request


def sse_frame(addr: str, channel: str, *, timeout: float = 10.0) -> dict:
    """连上通道读第一帧,返回解析后的 JSON。"""
    url = f"{addr}/events?ch={channel}"
    req = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = r.headers.get("Content-Type", "")
            if "text/event-stream" not in ctype:
                raise AssertionError(f"不是事件流:{ctype}")
            while True:
                chunk = r.readline()
                if not chunk:
                    raise AssertionError("事件流在首帧前结束")
                line = chunk.decode("utf-8", "replace").strip()
                if not line:
                    continue
                if line.startswith("data:"):
                    return json.loads(line[len("data:") :].strip())
    except TimeoutError as e:  # 读超时:通道没有首帧(通常是没有初始推送)
        raise AssertionError("等首帧超时:该通道没有推送初始状态") from e
