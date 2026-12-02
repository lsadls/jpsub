"""验收:启动时的日志轮转与保留期清理(utils.rotate_logs)。

钉住三件事:
- `logs/home.log` / `logs/debug.log` 超过阈值才改名 `.1`(小文件不动),
  只留一份 `.1`(再超限时覆盖旧的那份);
- `logs/*.log.1` 与 `logs/debug/` 里的 OCR 拼接图过了保留期就删;
- 目录不存在/只读等异常不抛(日志整理绝不能挡住主流程)。

运行:``.venv/bin/python tests/verify_logs.py``;全部通过时退出码 0。
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jpsub import utils  # noqa: E402

_passed = 0
_failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"[ok  ] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}{(' ' + detail) if detail else ''}")


def _age(p: Path, days: float) -> None:
    t = time.time() - days * 86400
    os.utime(p, (t, t))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="jpsub_logs_"))
    logs = tmp / "logs"
    logs.mkdir()
    try:
        # 1) 小文件不轮转
        small = logs / "home.log"
        small.write_text("x" * 1024, encoding="utf-8")
        utils.rotate_logs(tmp)
        check("小日志不轮转", small.exists() and not (logs / "home.log.1").exists())

        # 2) 超限轮转成 .1,主日志消失(下次启动重新写)
        small.write_text("y" * (utils.LOG_MAX_BYTES + 1), encoding="utf-8")
        utils.rotate_logs(tmp)
        rolled = logs / "home.log.1"
        check(
            "超限日志改名为 .1",
            rolled.exists() and not small.exists() and rolled.stat().st_size > utils.LOG_MAX_BYTES,
        )

        # 3) 再超限:覆盖旧的 .1,不产生 .2
        small.write_text("z" * (utils.LOG_MAX_BYTES + 2), encoding="utf-8")
        utils.rotate_logs(tmp)
        check(
            "只保留一份 .1(覆盖旧的)",
            rolled.read_text(encoding="utf-8").startswith("z")
            and not (logs / "home.log.2").exists(),
        )

        # 4) debug.log 同一套规则
        dbg = logs / "debug.log"
        dbg.write_text("d" * (utils.LOG_MAX_BYTES + 1), encoding="utf-8")
        utils.rotate_logs(tmp)
        check("debug.log 同样轮转", (logs / "debug.log.1").exists() and not dbg.exists())

        # 5) 过期清理:.1 备份与 logs/debug/ 拼接图
        old_roll = logs / "old.log.1"
        old_roll.write_text("old", encoding="utf-8")
        _age(old_roll, utils.LOG_KEEP_DAYS + 1)
        dbgdir = logs / "debug"
        dbgdir.mkdir()
        old_img = dbgdir / "ocr_batch_frame_000001.jpg.png"
        old_img.write_bytes(b"\x89PNG")
        _age(old_img, utils.LOG_KEEP_DAYS + 1)
        new_img = dbgdir / "ocr_batch_000004.jpg.png"
        new_img.write_bytes(b"\x89PNG")
        utils.rotate_logs(tmp)
        check("过期 .1 备份被删", not old_roll.exists(), str(old_roll))
        check("过期 OCR 拼接图被删", not old_img.exists(), str(old_img))
        check("未过期拼接图保留", new_img.exists(), str(new_img))
        check(
            "未过期的 .1 保留",
            rolled.exists() and (logs / "debug.log.1").exists(),
            str(sorted(p.name for p in logs.iterdir())),
        )

        # 6) 目录不存在不抛
        missing = tmp / "nope"
        try:
            utils.rotate_logs(missing)
            check("logs/ 不存在时不抛异常", True)
        except Exception as e:  # noqa: BLE001
            check("logs/ 不存在时不抛异常", False, f"{type(e).__name__}: {e}")
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {_passed} 项,失败 {_failed} 项")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
