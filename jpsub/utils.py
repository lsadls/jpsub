"""跨模块复用的小工具:调试日志、视频扩展名、浏览器编辑器自动保存脚本。"""
from __future__ import annotations

import json
import time
from pathlib import Path

VID_EXTS = (".mp4", ".mkv", ".webm")


def read_glossary(paths) -> dict[str, str]:
    """解析名词对照表文件(每行「原文 译文」,Tab 或首个空白分隔,`#` 注释),
    按给定顺序后加载覆盖同名词条;不存在的文件跳过。"""
    gloss: dict[str, str] = {}
    for path in paths:
        f = Path(path)
        if not f.is_file():
            continue
        for ln in f.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            k, sep, v = ln.partition("\t")
            if not sep:
                k, _, v = ln.partition(" ")
            k, v = k.strip(), v.strip()
            if k and v:
                gloss[k] = v
    return gloss

# ---------- 全流程调试日志(--debug):事件按行写 logs/debug.log ----------

DEBUG = False  # 由 cli --debug 打开;关闭时 dbg() 零开销
_DBG_MAX = 4000  # 单个事件的列表类字段截断长度,避免日志爆炸


def _truncate(v):
    if isinstance(v, list) and len(v) > _DBG_MAX:
        return v[:_DBG_MAX] + [f"...(+{len(v) - _DBG_MAX})"]
    return v


def dbg(evt: dict) -> None:
    """追加一条调试事件到 logs/debug.log;DEBUG 为假时直接返回。"""
    if not DEBUG:
        return
    evt = {k: _truncate(v) for k, v in evt.items()}
    line = json.dumps(evt, ensure_ascii=False, default=str)
    p = Path(__file__).resolve().parent.parent / "logs" / "debug.log"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {line}\n")
    except OSError:
        pass


def atomic_write_text(path, text: str) -> None:
    """写文本文件:先写同目录临时文件再 os.replace。

    直接 ``write_text`` 覆盖时,进程被杀/断电会留下半截 JSON,编辑器与流水线
    下次读到就整页白屏(工作目录里的数据文件都是这种情况)。
    """
    import os
    import uuid
    from pathlib import Path

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    # tmp 名唯一:同一文件的两个写者(翻译线程与 /save)共用固定 .tmp 时,
    # 「原子替换」会退化成发布一份交错内容
    tmp = p.with_name(f"{p.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fp:
            fp.write(text)
            fp.flush()
            os.fsync(fp.fileno())  # 掉电前落盘,否则 replace 后可能读到空文件
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


# 浏览器编辑器通用自动保存:操作只标脏,60 秒(或页面隐藏)才真正落盘。
# saveFn(auto) 的 auto=true 表示自动保存,服务端据此跳过备份;edit(字幕)与 mask(打码)共用。
