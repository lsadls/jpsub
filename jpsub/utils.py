"""跨模块复用的小工具:调试日志、视频扩展名、浏览器编辑器自动保存脚本。"""
from __future__ import annotations

import json
import time
from pathlib import Path

VID_EXTS = (".mp4", ".mkv", ".webm")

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


# 浏览器编辑器通用自动保存:操作只标脏,60 秒(或页面隐藏)才真正落盘。
# saveFn(auto) 的 auto=true 表示自动保存,服务端据此跳过备份;edit(字幕)与 mask(打码)共用。
AUTOSAVE_JS = """
function mkAutosave(saveFn,ms=60000){
  let dirty=false;
  window.markDirty=()=>{dirty=true};
  const flush=()=>{if(dirty){dirty=false;try{saveFn(true)}catch(e){}}};
  setInterval(flush,ms);
  addEventListener('pagehide',()=>{if(dirty){dirty=false;try{saveFn(true)}catch(e){}}});
}
"""
