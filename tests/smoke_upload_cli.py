"""smoke:投稿 CLI 入口端到端(无 cookie 场景)。

构造最小工作目录(info.txt + 假视频),跑 `jpsub upload <dir>`,断言:
  - 进程不崩溃(无 Traceback / ImportError / AttributeError);
  - 给出可读的「未登录」提示;
  - 退出码非 0。
测试进程内三重隔离(防真实投稿污染账号):清空 BILI_COOKIE、把程序根(.env 真源)
换成空临时目录、禁掉 requests 发请求;跑前还自检 cookie_doc() 必须为空。任何一层
失效都让测试自己报错,而不是真的向 B 站投稿。
覆盖 upload.py 的 read_info 与 cookie 检查,以及 CLI 在未登录时的早退路径;
build_meta/_find_upload_video 走不到(cookie 检查先返回),它们由
tests/verify_upload_local.py 覆盖。

运行:.venv/bin/python tests/smoke_upload_cli.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# 子进程代码:三重隔离 + 自检,绝不带着真实登录态跑 upload
CHILD_CODE = """\
import sys, tempfile
from pathlib import Path
from jpsub import settings
settings.BILI_COOKIE = ''
settings.program_root = lambda: Path(tempfile.mkdtemp(prefix='jpsub-up-'))
from jpsub import upload as _up
if _up.cookie_doc() is not None:
    sys.exit('隔离失败:BILI_COOKIE 未清空,拒绝执行(否则会真实投稿)')
import requests
def _no_net(*a, **k):
    raise RuntimeError('测试禁止联网:出现此错说明会真实投稿')
requests.Session.request = _no_net
requests.Session.send = _no_net
from jpsub.cli import main
sys.exit(main(sys.argv[1:]))
"""


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="jpsub-up-smoke-") as td:
        work = Path(td) / "条目.jpsub"
        work.mkdir()
        (work / "info.txt").write_text(
            "https://www.nicovideo.jp/watch/sm9\n"
            "原标题:测试标题\n"
            "原作者:某人\n"
            "投稿时间:2026-01-01\n"
            "原简介:简介第一行\n"
            "标签:测试,搬运\n",
            encoding="utf-8",
        )
        (work / "video.mp4").write_bytes(b"\x00" * 2048)
        # 隔离 HOME 只挡旧版 $HOME cookie;当前真源是程序根 .env(见 CHILD_CODE)
        home = Path(td) / "home"
        home.mkdir()

        env = dict(os.environ)
        env["HOME"] = str(home)
        env["PYTHONPATH"] = str(REPO)

        p = subprocess.run(
            [sys.executable, "-c", CHILD_CODE, "upload", str(work)],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        out = p.stdout + p.stderr
        print("--- 输出 ---")
        print(out.strip()[-500:])
        print("--- 退出码:", p.returncode, "---")

        fails = []
        for bad in (
            "Traceback",
            "ImportError",
            "ModuleNotFoundError",
            "AttributeError",
        ):
            if bad in out:
                fails.append(f"输出出现 {bad}")
        if "未登录" not in out:
            fails.append("未给出「未登录」提示")
        if p.returncode == 0:
            fails.append("未登录仍返回成功退出码")
        if "投稿成功" in out:
            fails.append("带着真实登录态投稿了(隔离失效)")
        if (work / "upload.json").exists():
            fails.append("留下了 upload.json:投稿链路真的跑过")

        if fails:
            for f in fails:
                print("FAIL", f)
            return 1
        print("PASS:投稿 CLI 入口可用,无 cookie 时给出可读提示且不崩溃")
        return 0


if __name__ == "__main__":
    sys.exit(main())
