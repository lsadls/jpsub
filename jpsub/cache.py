"""翻译缓存:JSON 持久化、原子写,跨批次/跨视频复用,零重复 token。"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


class TranslationCache:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._data: dict[str, str] = {}
        if self.path.exists():
            # 缓存是可再生数据:文件损坏(手工编辑坏、磁盘半截写、旧版本存成 list)
            # 时按空缓存继续,不能抛出把整个翻译/渲染流程崩掉
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError, UnicodeDecodeError:
                # 内容坏了按空缓存继续(可再生数据);OSError 不吞:路径是目录/
                # 权限不足这类问题必须暴露,否则下一次 save 会静默覆盖掉它
                data = None
            if isinstance(data, dict):
                # 值必须是字符串,非字符串条目一律丢弃(get 会 .strip())
                self._data = {k: v for k, v in data.items() if isinstance(v, str)}

    def get(self, src: str) -> str | None:
        v = self._data.get(src)
        if v is None:
            return None
        from .handoff import is_bad_tr

        # 占位([[原句]])与混入拒绝语的旧缓存都视为没有:src 就是缓存键,
        # 传进去才能认出「译文里夹着这句原文的占位」
        return None if is_bad_tr(v, src) else v

    def put(self, src: str, dst: str) -> None:
        self._data[src] = dst

    def remove(self, src: str) -> None:
        """删除缓存条目(重翻指定句子时使用,使该句重新请求 AI)。"""
        self._data.pop(src, None)

    def __len__(self) -> int:
        return len(self._data)

    def save(self) -> None:
        """原子写:先写临时文件再替换,避免中断留下半截 JSON。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
