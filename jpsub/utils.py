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

# ---------- 帧编号字体(OCR 拼接图用) ----------

# 编号字体候选:跨平台系统字体,全缺失时退回 Pillow 内置字体
_MARKER_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/wenquanyi/wqy-zenhei/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyhbd.ttc",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)


def marker_font(size: int):
    """编号绘制字体:依次尝试系统字体,全部不可用则用内置默认字体。"""
    from PIL import ImageFont

    for fp in _MARKER_FONTS:
        try:
            return ImageFont.truetype(fp, size)
        except OSError:
            continue
    for kw in ({"size": size}, {}):
        try:
            return ImageFont.load_default(**kw)
        except TypeError:
            continue
    return None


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


# ---------- 日志轮转(启动时):按大小留一份 .1,调试图片按保留期清理 ----------
LOG_MAX_BYTES = 5 * 1024 * 1024  # 单个日志文件的轮转阈值
LOG_KEEP_DAYS = 7  # .1 备份与 logs/debug/ 拼接图的保留天数


def rotate_logs(root: Path | None = None) -> None:
    """启动时整理日志目录,避免无限增长。

    - `logs/home.log` / `logs/debug.log` 超过 `LOG_MAX_BYTES` 时改名成同名 `.1`
      (只留一份,覆盖旧的 `.1`);运行中不轮转,否则一次运行的输出会被劈成两半;
    - `logs/*.log.1` 与 `logs/debug/` 下的 OCR 拼接图超过 `LOG_KEEP_DAYS` 天就删掉。

    root = 程序根(默认本包的上一级)。失败一律忽略:日志整理绝不能挡住主流程。
    """
    base = Path(root) if root else Path(__file__).resolve().parent.parent
    logs = base / "logs"
    for name in ("home.log", "debug.log"):
        p = logs / name
        try:
            if p.stat().st_size > LOG_MAX_BYTES:
                p.replace(p.with_name(name + ".1"))  # 覆盖上一份,只保留最近一次
        except OSError:
            pass
    deadline = time.time() - LOG_KEEP_DAYS * 86400
    for p in [*logs.glob("*.log.1"), *(logs / "debug").glob("*")]:
        try:
            if p.is_file() and p.stat().st_mtime < deadline:
                p.unlink()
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
