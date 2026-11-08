"""显式端点 → 任务请求的描述对象与字段取值。

主页的 ``POST /job/<action>`` 让前端只发**具名字段**;把字段翻成 argv、任务名和执行
方式的工作放在这里,各 ``_job_*`` 构造器只关心「这个动作要哪些字段」。

以前前端发 ``{sub, flags[]}``、服务端再拼回命令行,等于把 CLI 参数表抄了两份:改一处
漏一处就静默错位。这里做的是同一件事的反面 —— 字段名就是契约,argv 只在一处生成。
"""

from __future__ import annotations

import re


class JobSpec:
    """一个待执行任务:argv + 任务名 + 执行方式。"""

    __slots__ = ("argv", "desc", "kind", "label", "mode")

    def __init__(
        self,
        argv: list[str],
        *,
        desc: str,
        label: str,
        mode: str = "spawn",  # spawn=子进程 / inline=进程内队列
        kind: str | None = None,
    ):
        self.argv = argv
        self.desc = desc
        self.label = label
        self.mode = mode
        self.kind = kind


def field(body: dict, key: str, limit: int = 400, *, collapse: bool = False) -> str:
    """取一个文本字段:去首尾空白并截断。

    ``collapse=True`` 才把内部空白压成单个半角空格 —— 只能用于**给人看的文案**
    (任务名)。目录名/视频名绝不能这么处理:日文目录名里的全角空格 U+3000 也在
    ``\\s`` 里,压成半角空格后路径就对不上了(实测「…配達員　投稿者：…」会被压成
    「…配達員 投稿者：…」,于是「有这个工作目录」被判定成不存在)。
    """
    text = str(body.get(key, "")).strip()
    if collapse:
        text = re.sub(r"\s+", " ", text)
    return text[:limit]


def flag(body: dict, key: str) -> list[str]:
    """布尔字段 → CLI 开关(``burn: true`` → ``--burn``)。"""
    return [f"--{key}"] if body.get(key) else []


def debug_flag(body: dict) -> list[str]:
    return ["--debug"] if body.get("debug") else []


def op_label(body: dict, sub: str, defaults: dict[str, str]) -> str:
    """任务名用按钮自己的文案(列表显示与用户点的按钮一致),缺省退回子命令默认名。"""
    return field(body, "label", 40, collapse=True) or defaults.get(sub, sub)
