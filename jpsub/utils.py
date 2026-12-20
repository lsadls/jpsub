"""跨模块复用的小工具:调试日志、视频扩展名、浏览器编辑器自动保存脚本。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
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


# ---------- 日志:统一落地 ----------
# 三种产物,全部由本模块写:
# - `logs/home-YYYYMMDD.log`:主页的事件流(任务生命周期、用户操作、失败原因),
#   给人看的一行一条,格式 `时间 级别 [任务] 事件 k=v`;
# - `logs/debug-YYYYMMDD.log`:`--debug` 的全流程事件,纯 JSONL(每行一个 JSON 对象),
#   可直接 `jq` 过滤;大字段(OCR 原文、段落全文)只留长度/摘要/指纹,原文以工作目录
#   的 `.jpsub/screens.json` 为准,日志不再重复存一份;
# - `logs/debug/`:OCR 多帧拼接图,按保留期清理。
# 目录可用 `JPSUB_LOG_DIR` 覆盖(验收脚本指到临时目录,测试噪音不进真实日志)。

LOG_DIR_ENV = "JPSUB_LOG_DIR"
LOG_MAX_BYTES = 5 * 1024 * 1024  # 单个日志文件的兜底阈值,超了改名 .1
LOG_KEEP_DAYS = 7  # 按天日志、.1 备份与 logs/debug/ 拼接图的保留天数

DEBUG = False  # 由 cli --debug 打开;关闭时 dbg() 零开销
RUN_ID = ""  # 本次运行标识,写进每条 debug 事件,便于把一次运行 grep 出来
_AI_SEQ = 0  # 本次运行第几次 AI 回答(debug 落盘文件序号)
_DBG_MAX = 200  # 列表类字段保留的最大条数
_DBG_STR = 200  # 单个字符串保留的最大字符数
_DBG_LONG = ("traceback", "stderr", "error", "cmd")  # 排查必需,单独放宽上限
_DBG_LONG_MAX = 4000  # 上述字段的上限(截中间、留头尾:异常结论在末尾)
_LOCK = threading.Lock()


def logs_dir(root: Path | None = None) -> Path:
    """日志目录:JPSUB_LOG_DIR 优先,其次 root/logs,默认程序根 logs/。"""
    env = os.environ.get(LOG_DIR_ENV, "").strip()
    if env:
        return Path(env)
    if root is not None:
        return Path(root) / "logs"
    from .settings import program_root

    return program_root() / "logs"


def _daily(name: str) -> Path:
    """按天分文件:`home-20261212.log`。一天一个文件,事后按日期定位。"""
    return logs_dir() / f"{name}-{time.strftime('%Y%m%d')}.log"


def _now() -> str:
    """时间戳带毫秒:同一秒内的多条事件也能排定先后。"""
    t = time.time()
    return f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))}.{int(t % 1 * 1000):03d}"


def _append(path: Path, line: str) -> None:
    """追加一行;任何失败都吞掉——日志绝不能挡住主流程。"""
    try:
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        pass


def _short(v, limit: int = 80) -> str:
    """把任意值压成一行:换行转 ⏎(否则一条事件被劈成多行),超长记字数。"""
    s = v if isinstance(v, str) else str(v)
    s = s.replace("\r", "").replace("\n", "⏎").replace("\t", " ").strip()
    if len(s) > limit:
        return f"<{len(s)}字>"
    return s


def home_log(level: str, label: str, event: str = "", **kv) -> None:
    """写一条主页日志:`时间 级别 [任务] 事件 k=v`。

    level ∈ DEBUG/INFO/WARN/ERROR;DEBUG 级只在 dbg 模式下进 debug 日志,
    不进 home 日志(如「页面关闭信号」这类每次刷新都会出现的噪音)。
    """
    if level == "DEBUG":
        dbg({"stage": "home", "evt": event or "debug", **kv, "label": label})
        return
    tag = _short(label or "主页", 60).replace("[", "(").replace("]", ")")
    parts = [f"{_now()} {level:<5} [{tag}]", event or "log"]
    for k, v in kv.items():
        # 失败原因与末尾输出是排查的主体,放宽上限;其余字段保持一行短摘要
        limit = 400 if k == "tail" else 240 if k in ("err", "at") else 200
        parts.append(f"{k}={_short(v, limit)}")
    _append(_daily("home"), " ".join(parts))


def set_run_id(argv=None) -> str:
    """生成本次运行的 run_id 并写一条 meta 事件(仅 --debug 时落盘)。"""
    global RUN_ID
    RUN_ID = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    dbg(
        {
            "evt": "meta",
            "argv": [str(a) for a in argv] if argv else None,
            "cwd": str(Path.cwd()),
            "platform": sys.platform,
            "debug": True,
        }
    )
    return RUN_ID


def _truncate_long(text: str) -> str:
    """长错误文本留头尾:ffmpeg/HTTP 的结论通常在末尾,砍掉末尾等于没记。"""
    if len(text) <= _DBG_LONG_MAX:
        return text
    head = _DBG_LONG_MAX // 4
    return f"{text[:head]}\n…(省略 {len(text) - _DBG_LONG_MAX} 字)…\n{text[-(_DBG_LONG_MAX - head) :]}"


def _truncate(v, depth: int = 0):
    """把事件里的大字段压成摘要:长文本留长度/首段/指纹,长列表留前 N 条。

    OCR 原文与段落全文在工作目录里都有权威副本(`.jpsub/screens.json`),
    日志再存一遍只会让单行涨到几千字节,排查时反而看不清。
    """
    if isinstance(v, str):
        if len(v) <= _DBG_STR:
            return v
        return {
            "len": len(v),
            "head": v[:40],
            "sha": hashlib.sha1(v.encode("utf-8", "replace")).hexdigest()[:8],
        }
    if isinstance(v, (list, tuple)):
        out = [_truncate(x, depth + 1) for x in v[:_DBG_MAX]]
        if len(v) > _DBG_MAX:
            out.append(f"...(+{len(v) - _DBG_MAX})")
        return out
    if isinstance(v, dict) and depth < 3:
        return {k: _truncate(x, depth + 1) for k, x in v.items()}
    return v


def dbg(evt) -> None:
    """追加一条调试事件到 logs/debug-YYYYMMDD.log(纯 JSONL);DEBUG 为假时直接返回。

    兼容传字符串(早期调用点 `dbg("...")`),统一包成 `{"msg": ...}`。
    """
    if not DEBUG:
        return
    if not isinstance(evt, dict):
        evt = {"msg": str(evt)}
    rec = {"ts": _now(), "run": RUN_ID or "-"}
    rec.update(
        {
            k: _truncate_long(v)
            if k in _DBG_LONG and isinstance(v, str)
            else _truncate(v)
            for k, v in evt.items()
        }
    )
    _append(_daily("debug"), json.dumps(rec, ensure_ascii=False, default=str))


def debug_ai_reply(
    reply: str,
    *,
    model: str = "",
    usage: dict | None = None,
    meta: dict | None = None,
) -> None:
    """--debug 时把一次 AI 的完整原始回答落盘到 logs/debug/ai-*.txt,再记一行索引。

    回答正文远超 debug 事件的摘要上限(如视觉整读一次 4–5k token),压成
    len/head/sha 就看不出块数为什么对不上;原文单独成文件,JSONL 里只放
    路径、模型、用量与批次摘要。落盘失败吞掉,日志绝不挡主流程。
    """
    if not DEBUG:
        return
    global _AI_SEQ
    with _LOCK:
        _AI_SEQ += 1
        seq = _AI_SEQ
    day = time.strftime("%Y%m%d")
    name = f"ai-{day}-{RUN_ID or 'x'}-{seq:03d}.txt"
    path = logs_dir() / "debug" / name
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(reply, encoding="utf-8")
    except OSError:
        return
    u = usage or {}
    pt = int(u.get("prompt_tokens") or 0)
    hit = min(int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0), pt)
    dbg(
        {
            "stage": "ai",
            "evt": "reply",
            "file": str(path),
            "chars": len(reply),
            "model": model,
            "prompt_tokens": pt,
            "cached_tokens": hit,
            "uncached_tokens": pt - hit,
            "completion_tokens": u.get("completion_tokens"),
            **(meta or {}),
        }
    )


def rotate_logs(root: Path | None = None) -> None:
    """启动时整理日志目录,避免无限增长。

    - 按天文件(`home-YYYYMMDD.log` / `debug-YYYYMMDD.log`)与旧名
      (`home.log` / `debug.log`)超过 `LOG_MAX_BYTES` 时改名成同名 `.1`;
      运行中不轮转,否则一次运行的输出会被劈成两半;
    - `logs/*.log`(过期的按天文件)、`logs/*.log.1` 与 `logs/debug/` 下的
      OCR 拼接图超过 `LOG_KEEP_DAYS` 天就删掉。

    root = 程序根(默认本包的上一级)。失败一律忽略:日志整理绝不能挡住主流程。
    """
    logs = logs_dir(root)
    for p in [*logs.glob("home*.log"), *logs.glob("debug*.log")]:
        try:
            if p.stat().st_size > LOG_MAX_BYTES:
                p.replace(p.with_name(p.name + ".1"))  # 覆盖上一份,只保留最近一次
        except OSError:
            pass
    deadline = time.time() - LOG_KEEP_DAYS * 86400
    for p in [
        *logs.glob("*.log"),
        *logs.glob("*.log.1"),
        *(logs / "debug").glob("*"),
    ]:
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
