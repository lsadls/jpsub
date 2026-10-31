"""masks.json 数据层:条目类型、读写与默认位置。

打码清单的格式与位置只有这里一处:
- 文件:JSON 数组,每条 {"start","end","x","y","w","h","effect","vol"};
- 位置:`<work>/.jpsub/masks.json`(手工),`masks.auto.json`(自动去人),
  `masks.sensitive.json`(敏感词)同目录不同名。

本模块不依赖 ffmpeg、PIL 或网页骨架;UI 与掩膜应用在 `jpsub.mask`,
自动检测在 `jpsub.deman`。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import workdir


@dataclass
class MaskEntry:
    start: float
    end: float
    x: int
    y: int
    w: int
    h: int
    effect: str  # blur / blur:N / color:RRGGBB / 图片路径 / mute(仅音频)
    vol: float = 1.0  # 该段音量倍率,1=不处理,0=静音


def parse_masks(path: Path) -> list[MaskEntry]:
    """读打码清单:masks.json(JSON 数组)。"""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    return _parse_items(json.loads(text))


def _parse_items(items: list) -> list[MaskEntry]:
    return [
        MaskEntry(
            float(m["start"]),
            float(m["end"]),
            int(m["x"]),
            int(m["y"]),
            int(m["w"]),
            int(m["h"]),
            str(m["effect"]),
            float(m.get("vol", 1.0)),
        )
        for m in items
    ]


def save_masks(entries: list[MaskEntry], path: Path) -> None:
    entries = sorted(entries, key=lambda m: m.start)
    path.parent.mkdir(parents=True, exist_ok=True)
    items = [
        {
            "start": m.start,
            "end": m.end,
            "x": m.x,
            "y": m.y,
            "w": m.w,
            "h": m.h,
            "effect": m.effect,
            "vol": m.vol,
        }
        for m in entries
    ]
    path.write_text(
        json.dumps(items, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )


def default_masks_path(video: Path) -> Path:
    """masks.json 默认放在视频工作目录的隐藏子目录 .jpsub/ 下。"""
    return workdir.WorkDir.of(video).masks
