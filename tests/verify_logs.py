"""验收:日志落地(utils 日志段 + progress 进度/噪音判定)。

钉住这些事:
- 按天分文件 `home-YYYYMMDD.log` / `debug-YYYYMMDD.log`,`JPSUB_LOG_DIR` 可改目录;
- 单文件超过 `LOG_MAX_BYTES` 改名 `.1`;过期的按天文件、`.1` 与 `logs/debug/`
  拼接图按 `LOG_KEEP_DAYS` 删除,目录不存在不抛;
- `home_log` 一条事件一行:多行值转 ⏎、超长值记字数,行宽不失控;
- `dbg` 传字符串不崩,长字符串压成 `len/head/sha` 摘要,`traceback` 这类
  排查必需字段保留头尾,每行是可直接解析的 JSON(带 `ts`/`run`);
- 进度行(生成掩膜/并发/frame=)与第三方噪音(probe_version/测速)可判定。

运行:``.venv/bin/python tests/verify_logs.py``;全部通过时退出码 0。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

from jpsub import progress, utils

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


def _daily(logs: Path, name: str) -> Path:
    return logs / f"{name}-{time.strftime('%Y%m%d')}.log"


def main() -> int:
    tmp = Path(harness.scratch(prefix="jpsub_logs_"))
    logs = tmp / "logs"
    logs.mkdir()
    old_env = os.environ.get(utils.LOG_DIR_ENV)
    old_debug = utils.DEBUG
    os.environ[utils.LOG_DIR_ENV] = str(logs)
    try:
        # 1) 目录注入与按天命名
        check("JPSUB_LOG_DIR 生效", utils.logs_dir() == logs, str(utils.logs_dir()))
        utils.home_log("INFO", "主页", "start", root="/x")
        home = _daily(logs, "home")
        check(
            "主页日志按天命名",
            home.exists(),
            str(sorted(p.name for p in logs.iterdir())),
        )

        # 2) 一条事件一行:多行值不劈行,超长值记字数
        utils.home_log("ERROR", "任务A", "fail", err="第一行\n第二行", tail="x" * 500)
        last = home.read_text(encoding="utf-8").strip().splitlines()[-1]
        check("多行值转 ⏎ 不劈行", "⏎" in last and "第一行" in last, last[:80])
        check("超长值只记字数", "<500字>" in last, last[:120])
        check("日志行宽受控", len(last) <= 700, f"{len(last)} 字符")

        # 3) 级别与任务标签
        check("带级别与任务标签", " ERROR " in last and "[任务A]" in last, last[:60])

        # 4) debug 日志:传字符串不崩、JSON 可解析、带 ts/run
        utils.DEBUG = True
        utils.set_run_id(["run", "x.mp4"])
        utils.dbg("打码 ffmpeg 失败")  # 早期调用点传的是字符串
        dbg = _daily(logs, "debug")
        check("dbg 接受字符串", dbg.exists())
        rows = [json.loads(ln) for ln in dbg.read_text(encoding="utf-8").splitlines()]
        check("debug 有日志行", bool(rows), "debug 日志为空")
        check(
            "debug 每行可解析",
            bool(rows) and all("ts" in r and "run" in r for r in rows),
            str(rows[:1]),
        )
        check("run_id 已写入", bool(utils.RUN_ID) and rows[-1]["run"] == utils.RUN_ID)
        check(
            "字符串事件包成 msg",
            rows[-1].get("msg") == "打码 ffmpeg 失败",
            str(rows[-1]),
        )
        # 4b) --debug 落盘 AI 完整原始回答:长文本不摘要,JSONL 只留索引
        utils.DEBUG = False
        utils.debug_ai_reply("关掉 debug 不写")
        dbgdir0 = logs / "debug"
        before = sorted(dbgdir0.glob("ai-*.txt")) if dbgdir0.exists() else []
        check("DEBUG 关闭时不落盘 AI 回答", before == [], str(before))
        utils.DEBUG = True
        reply = "S:あ\nT:啊\n" * 200  # 远超 200 字摘要上限
        utils.debug_ai_reply(
            reply,
            model="vm-1",
            usage={
                "prompt_tokens": 11,
                "completion_tokens": 22,
                "prompt_tokens_details": {"cached_tokens": 4},
            },
            meta={"images": 10, "last": "接着来 10 张图"},
        )
        files = sorted((logs / "debug").glob("ai-*.txt"))
        check(
            "AI 回答全文单独落盘",
            len(files) == 1 and files[0].read_text(encoding="utf-8") == reply,
            str(files),
        )
        row = json.loads(dbg.read_text(encoding="utf-8").splitlines()[-1])
        check(
            "debug 日志有 AI 回答索引",
            row.get("stage") == "ai"
            and row.get("evt") == "reply"
            and row.get("file") == str(files[0])
            and row.get("chars") == len(reply)
            and row.get("prompt_tokens") == 11
            and row.get("cached_tokens") == 4
            and row.get("uncached_tokens") == 7
            and row.get("completion_tokens") == 22
            and row.get("images") == 10
            and row.get("model") == "vm-1",
            str(row),
        )

        # 5) 大字段摘要化:长文本 → len/head/sha,不整段落盘
        big = "ミッション・チンポッシブル" * 200
        utils.dbg({"stage": "ocr", "evt": "texts", "items": [{"text": big}]})
        row = json.loads(dbg.read_text(encoding="utf-8").splitlines()[-1])
        cell = row["items"][0]["text"]
        check(
            "长文本压成摘要",
            isinstance(cell, dict) and cell["len"] == len(big) and "sha" in cell,
            str(cell)[:80],
        )
        check("摘要行体积可控", len(json.dumps(row, ensure_ascii=False)) < 600)

        # 6) 排查必需字段保留头尾
        tb = "A" * (utils._DBG_LONG_MAX + 1000) + "ERROR_TAIL"
        utils.dbg({"stage": "run", "evt": "fatal", "traceback": tb})
        row = json.loads(dbg.read_text(encoding="utf-8").splitlines()[-1])
        check("traceback 保留末尾", row["traceback"].endswith("ERROR_TAIL"))
        check("traceback 有省略提示", "省略" in row["traceback"])

        # 7) 超限轮转成 .1,再超限覆盖旧的 .1(不产生 .2)
        utils.DEBUG = False
        home.write_text("y" * (utils.LOG_MAX_BYTES + 1), encoding="utf-8")
        utils.rotate_logs()
        rolled = home.with_name(home.name + ".1")
        check("超限日志改名为 .1", rolled.exists() and not home.exists())
        home.write_text("z" * (utils.LOG_MAX_BYTES + 2), encoding="utf-8")
        utils.rotate_logs()
        check(
            "只保留一份 .1(覆盖旧的)",
            rolled.read_text(encoding="utf-8").startswith("z")
            and not home.with_name(home.name + ".2").exists(),
        )

        # 8) 过期清理:按天文件、.1 与 logs/debug/ 拼接图
        old_day = logs / "home-20200101.log"
        old_day.write_text("old", encoding="utf-8")
        _age(old_day, utils.LOG_KEEP_DAYS + 1)
        dbgdir = logs / "debug"
        dbgdir.mkdir(exist_ok=True)
        old_img = dbgdir / "ocr_batch_frame_000001.jpg.png"
        old_img.write_bytes(b"\x89PNG")
        _age(old_img, utils.LOG_KEEP_DAYS + 1)
        new_img = dbgdir / "ocr_batch_000004.jpg.png"
        new_img.write_bytes(b"\x89PNG")
        utils.rotate_logs()
        check("过期按天日志被删", not old_day.exists(), str(old_day))
        check("过期 OCR 拼接图被删", not old_img.exists(), str(old_img))
        check("未过期拼接图保留", new_img.exists(), str(new_img))
        check("未过期的 .1 保留", rolled.exists())

        # 9) 目录不存在不抛
        try:
            utils.rotate_logs(tmp / "nope")
            check("logs/ 不存在时不抛异常", True)
        except Exception as e:  # noqa: BLE001
            check("logs/ 不存在时不抛异常", False, f"{type(e).__name__}: {e}")

        # 10) 进度/噪音判定:这两类不进主页日志
        for line in (
            "生成掩膜 999/3399",
            "OCR 12/1742",
            "运行中…",
            "frame=  216 fps=0.0",
        ):
            check(f"进度行判定:{line[:16]}", progress.is_progress(line))
        for line in ("合并为 29 条字幕", "抽到 1742 帧 (crop=1)", "翻译完成"):
            check(f"结论行不算进度:{line[:16]}", not progress.is_progress(line))
        for line in (
            "probe_version=20250923&upcdn=tx&zone=cs 0.22",
            "26.06MB/s => 100.0%",
            "使用cookies上传",
        ):
            check(f"噪音行判定:{line[:16]}", progress.is_noise(line))
        check("业务行不算噪音", not progress.is_noise("投稿成功:BV1HMyAz6Ey2"))
        # 回车进度与后续输出粘连成一行时不能整行当噪音:BV 号就在里面
        check(
            "粘连的进度行保留业务信息",
            not progress.is_noise("5.96MB/s => 50.0%投稿成功:BV1HMyAz6Ey2"),
        )
    finally:
        utils.DEBUG = old_debug
        if old_env is None:
            os.environ.pop(utils.LOG_DIR_ENV, None)
        else:
            os.environ[utils.LOG_DIR_ENV] = old_env
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {_passed} 项,失败 {_failed} 项")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
