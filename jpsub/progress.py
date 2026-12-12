"""共享的进度输出捕获:主页/编辑器等 GUI 的后台任务统一用 LineCapture
接住 print/tqdm 输出,整理成完整行后回调,各处展示行为一致。"""

from __future__ import annotations

import contextlib
import re
import time

# 逐帧/逐句的中间态进度:只该刷在任务状态行上,不该逐条写进日志(一次运行
# 就是几千行)。OCR/掩膜/翻译并发/ffmpeg -stats 都在这里。
_PROGRESS = re.compile(
    r"^(?:OCR|生成掩膜|视觉整读|抽取帧)\s+\d+/\d+$"
    r"|^\S+\s+\d+/\d+$"
    r"|^\[\d+/\d+\]"
    r"|^\[并发 \d+ 对话\]"
    r"|^frame="
    r"|^运行中…?$"
    r"|^\d+%"
)

# 第三方库(biliup)的内部探针与测速行:对排查无信息量,只在 --debug 落盘。
_NOISE = re.compile(
    r"^probe_version="
    r"|^\d+\.?\d*MB/s => [\d.]+%$"
    r"|^使用\S*上传$"
    r"|^收到页面关闭信号"
)


def is_progress(line: str) -> bool:
    """这一行是不是中间态进度(不该进日志)。"""
    return bool(_PROGRESS.match(line.strip()))


def is_noise(line: str) -> bool:
    """这一行是不是第三方库噪音(只在 debug 日志里留)。"""
    return bool(_NOISE.match(line.strip()))


def sanitize(line: str) -> str:
    """去 ANSI 颜色码;tqdm 进度条压缩成「名称 百分比 (数字)」。"""
    line = re.sub(r"\x1b\[[0-9;]*m", "", line)
    m = re.match(r"^(.*?):\s*(\d+)%\|[^|]*\|\s*([^[\s]+)", line)
    if m:
        return f"{m.group(1).strip()} {m.group(2)}% ({m.group(3)})"
    return line


class LineCapture:
    """stdout/stderr 替身:按 \\r/\\n 切行,经 sanitize 后逐行回调 on_line。

    echo 传真实流可同步落地终端(便于排查);guard 为可选的()
    返回 False 即抛「已被用户终止」,供主页终止按钮使用。
    """

    def __init__(self, on_line, *, echo=None, guard=None):
        self.on_line = on_line
        self.echo = echo
        self.guard = guard
        self._buf = ""

    def write(self, s: str) -> int:
        if self.guard is not None and not self.guard():
            raise RuntimeError("已被用户终止")
        if self.echo is not None:
            try:
                self.echo.write(s)
            except Exception:  # noqa: BLE001, S110
                pass
        self._buf += s
        parts = re.split(r"[\r\n]", self._buf)
        self._buf = parts[-1]  # 残尾留给下次拼接(tqdm 按 \r 原地刷新)
        for p in parts[:-1]:
            line = sanitize(p.strip())
            if line:
                self.on_line(line)
        return len(s)

    def flush(self) -> None:
        pass


class Reporter:
    """各流水线阶段共用的单行进度输出(三态合一):
    - on_line 给定(GUI/主页):每行文本回调给上层展示;
    - 否则 quiet=True 静默、quiet=False 终端 \\r 原地刷新(不刷屏)。
    close() 完成后换行,让后续输出另起一行。
    """

    def __init__(self, *, on_line=None, quiet: bool = False):
        self.on_line = on_line
        self.quiet = quiet

    def line(self, text: str) -> None:
        """中间态进度:原地刷新,不留在终端历史里。"""
        if self.on_line is not None:
            self.on_line(text)
        elif not self.quiet:
            print(f"\r{text}  ", end="", flush=True)  # 尾部补空格盖掉上一行残留

    def step(self, text: str) -> None:
        """阶段结论:换行留痕(与 line 的原地刷新区分开)。"""
        if self.on_line is not None:
            self.on_line(text)
        elif not self.quiet:
            print(f"\r{text}  ")

    @contextlib.contextmanager
    def stage(self, name: str):
        """给一段流程计时,结束时打一行「[阶段] 用时 N.Ns」。"""
        t0 = time.monotonic()
        yield
        self.step(f"[{name}] 用时 {time.monotonic() - t0:.1f}s")

    def close(self) -> None:
        if not self.quiet:
            print()
