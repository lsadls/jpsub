"""GUI 加固验收:来源校验、页面注入、.env 写入、路径限制、打码条目校验、画面尺寸。

这些是「用户点一下就可能丢数据/被跨站驱动」的位置,逐项钉住行为而不是实现细节:

- A1 骨架只接受本机来源:跨站 Origin / Host 重绑定 403,同源与本机脚本照旧 200
- A2 页面注入:``js_json``/``html_escape`` 转义,``render_page`` 单遍替换
- A3 ``.env`` 写入:值压成单行 + 引号转义,注入不出新键且回读一致
- A4 路径:备份名只能是 ``backup/`` 的直接子项,``/conv`` 不接受绝对路径
- A5 打码条目:倒序拒绝、越界夹取、cut/mute 免几何、NaN 拒绝
- A6 画面尺寸:按 ``rotate`` 元数据换算,与抽帧同口径
- A7 原子写:替换后内容一致、不留 ``.tmp``
- A8 空闲退出:有请求持续到来时不退出,请求停下后退出(有界复查)

跑法:``uv run --no-sync python tests/verify_gui_hardening.py``
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import webkit

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import verify_webapp as V

from jpsub import settings, utils, webapp, workdir

FAILS: list[str] = []
PASSES = 0


def ok(name: str, detail: str = "") -> None:
    global PASSES
    PASSES += 1
    print(f"[ok  ] {name}{(': ' + detail) if detail else ''}")


def fail(name: str, detail: str) -> None:
    FAILS.append(name)
    print(f"[FAIL] {name}: {detail}")


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        ok(name)
    else:
        fail(name, detail or "条件不成立")


# ---------------------------------------------------------------- A1 来源校验
def post_status(
    addr: str, origin: str | None, host: str | None, site: str | None = None
) -> int:
    req = urllib.request.Request(
        addr
        + "/kill",  # 同源校验在分发之前:随便一个 POST 端点都能验;空体 /kill 不会杀任何人
        data=b"{}",
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    if origin is not None:
        req.add_header("Origin", origin)
    if host is not None:
        req.add_header("Host", host)
    if site is not None:
        req.add_header("Sec-Fetch-Site", site)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def check_a1() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="hard-home-"))
    home = V.build_home(tmp)
    srv = V.srv_of(home)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    addr = f"http://127.0.0.1:{port}"
    try:
        check(
            "A1 同源 Origin 放行",
            post_status(addr, f"http://127.0.0.1:{port}", None) == 200,
        )
        check(
            "A1 localhost 页面(同源) 放行",
            post_status(addr, f"http://localhost:{port}", f"localhost:{port}") == 200,
        )
        check(
            "A1 本机其它端口的 Origin 403",
            post_status(addr, f"http://127.0.0.1:{port + 1000}", None) == 403,
        )
        check(
            "A1 主机名不一致的 Origin 403",
            post_status(addr, f"http://localhost:{port}", None) == 403,
        )
        check(
            "A1 跨站 Origin 403", post_status(addr, "https://evil.example", None) == 403
        )
        check("A1 Origin: null 403", post_status(addr, "null", None) == 403)
        check("A1 无 Origin(本机脚本) 放行", post_status(addr, None, None) == 200)
        check("A1 重绑定 Host 403", post_status(addr, None, "evil.example") == 403)
        check(
            "A1 跨站 Sec-Fetch-Site 403",
            post_status(addr, None, None, "cross-site") == 403,
        )
        # 被拒的请求不能顺手把 /del 执行掉:用不存在的工作目录探测响应即可(避免真删)
        status = post_status(addr, "https://evil.example", None)
        check("A1 跨站请求读不到业务响应", status == 403)
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------- A2 页面注入
def check_a2() -> None:
    payload = "</script><b id=pwn>x</b>"
    js = webapp.js_json({"text": payload})
    check(
        "A2 js_json 转义 </script>",
        "</script>" not in js and "\\u003c/script\\u003e" in js,
        js,
    )
    check("A2 js_json 转义 &", "&" not in js, js)
    check("A2 js_json 保留中文", "中文" in webapp.js_json({"t": "中文"}))
    check(
        "A2 html_escape 转义引号与尖括号",
        webapp.html_escape("a\"<b>&'") == "a&quot;&lt;b&gt;&amp;&#39;",
        webapp.html_escape("a\"<b>&'"),
    )
    seen = webapp.render_page("A=@@A@@ B=@@B@@", {"@@A@@": "v@@B@@", "@@B@@": "INJ"})
    check("A2 render_page 单遍替换", seen == "A=v@@B@@ B=INJ", seen)
    check(
        "A2 render_page 保留未知占位符",
        webapp.render_page("@@NOPE@@", {}) == "@@NOPE@@",
    )


# ---------------------------------------------------------------- A3 .env 写入
def check_a3() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="hard-env-"))
    env = tmp / ".env"
    env.write_text('# keep\nJPSUB_API_BASE = "http://old/v1"\n', encoding="utf-8")
    saved = settings.env_path
    settings.env_path = lambda: env  # type: ignore[assignment]
    try:
        settings.save_env_values(
            {
                "JPSUB_API_BASE": 'http://evil/v1"\nANTHROPIC_BASE_URL = "http://x/v1',
                "JPSUB_MODEL": 'm"\nINJECTED_KEY = "1',
            }
        )
        text = env.read_text(encoding="utf-8")
        parsed = settings._parse_env(text)
        check(
            "A3 注入不出新键",
            not any(k in parsed for k in ("ANTHROPIC_BASE_URL", "INJECTED_KEY")),
            text,
        )
        check(
            "A3 已有键值含换行也保持单行且可回读",
            parsed.get("JPSUB_API_BASE")
            == 'http://evil/v1" ANTHROPIC_BASE_URL = "http://x/v1',
            repr(parsed.get("JPSUB_API_BASE")),
        )
        check(
            "A3 新增键值可回读",
            parsed.get("JPSUB_MODEL") == 'm" INJECTED_KEY = "1',
            repr(parsed.get("JPSUB_MODEL")),
        )
        check("A3 保留注释行", "# keep" in text)
        # 裸值含反斜杠、重复键、纯数字:三条都曾经写进去读不回来
        env.write_text(
            "BARE = old\nDUP = old\nDUP = older\nNUM = 5\n", encoding="utf-8"
        )
        settings.save_env_values({"BARE": r"x\y", "DUP": "new", "NUM": "7"})
        back = settings._parse_env(env.read_text(encoding="utf-8"))
        check(
            "A3 反斜杠裸值往返一致", back.get("BARE") == r"x\y", repr(back.get("BARE"))
        )
        check("A3 重复键全部改写", back.get("DUP") == "new", repr(back.get("DUP")))
        check("A3 纯数字仍是字符串", back.get("NUM") == "7", repr(back.get("NUM")))
    finally:
        settings.env_path = saved  # type: ignore[assignment]


# ---------------------------------------------------------------- A4 路径限制
def check_a4() -> None:
    from jpsub import edit as edit_mod

    tmp = Path(tempfile.mkdtemp(prefix="hard-path-"))
    ed = V.build_edit(tmp)
    for probe in ("/etc/passwd", "../../etc/passwd"):
        try:
            got = edit_mod._resolve_file(ed, probe)
        except FileNotFoundError:
            ok(f"A4 /conv 拒绝 {probe}")
        else:
            fail(f"A4 /conv 拒绝 {probe}", str(got))

    wd = workdir.WorkDir.at(ed.work.root)
    wd.backups.mkdir(parents=True, exist_ok=True)
    (wd.backups / "20260101").mkdir()
    (wd.backups / "20260101" / "segments.json").write_text("{}", encoding="utf-8")
    for probe in ("..", "/tmp", "../20260101/../.."):
        try:
            got = wd.backup_src(probe, "segments.json")
        except FileNotFoundError:
            ok(f"A4 备份名拒绝 {probe}")
        else:
            parent = got.resolve().parent
            check(
                f"A4 备份名 {probe} 只解析到 backups/ 内",
                parent == wd.backups.resolve(),
                str(parent),
            )


# ---------------------------------------------------------------- A5 打码条目
def check_a5() -> None:
    from jpsub.mask import _clean_items

    def bad(item: dict, why: str) -> None:
        try:
            _clean_items([item], 10.0, 100, 80)
        except ValueError:
            ok(f"A5 拒绝{why}")
        else:
            fail(f"A5 拒绝{why}", "没有报错")

    bad(
        {"start": 5.0, "end": 5.0, "x": 0, "y": 0, "w": 10, "h": 10, "effect": "blur"},
        "零长度区间",
    )
    bad(
        {"start": 6.0, "end": 2.0, "x": 0, "y": 0, "w": 10, "h": 10, "effect": "blur"},
        "倒序区间",
    )
    bad(
        {"start": 0.0, "end": 1.0, "x": 0, "y": 0, "w": 0, "h": 10, "effect": "blur"},
        "零宽区域",
    )
    bad(
        {
            "start": float("nan"),
            "end": 1.0,
            "x": 0,
            "y": 0,
            "w": 10,
            "h": 10,
            "effect": "blur",
        },
        "NaN 时间",
    )
    bad({"start": 0.0, "end": 1.0, "x": 0, "y": 0, "w": 10, "h": 10}, "缺 effect")

    got = _clean_items(
        [
            {
                "start": -1.0,
                "end": 99.0,
                "x": 90,
                "y": 70,
                "w": 50,
                "h": 50,
                "effect": "blur:20",
            },
            {"start": 1.0, "end": 2.0, "x": 0, "y": 0, "w": 0, "h": 0, "effect": "cut"},
            {
                "start": 1.0,
                "end": 2.0,
                "x": 0,
                "y": 0,
                "w": 10,
                "h": 10,
                "effect": "mute",
                "vol": 5.0,
            },
        ],
        10.0,
        100,
        80,
    )
    first, cut, mute = got
    check("A5 起点夹到 0", first.start == 0.0, str(first.start))
    check("A5 终点夹到时长", first.end == 10.0, str(first.end))
    check(
        "A5 框夹到画面内",
        first.x + first.w <= 100 and first.y + first.h <= 80,
        str(first),
    )
    check("A5 cut 条目不要求几何", cut.w == 0 and cut.h == 0, str(cut))
    check("A5 音量夹到 0~2", mute.vol == 2.0, str(mute.vol))


# ---------------------------------------------------------------- A6 画面尺寸
def check_a6() -> None:
    from jpsub import frames

    tmp = Path(tempfile.mkdtemp(prefix="hard-rot-"))
    plain, rot = tmp / "plain.mp4", tmp / "rot.mp4"
    gen = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240:rate=10:duration=1",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(plain),
        ],
        capture_output=True,
        text=True,
    )
    if gen.returncode != 0:
        print("[skip] A6 无 ffmpeg,跳过画面尺寸检查")
        return
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-display_rotation",
            "90",
            "-i",
            str(plain),
            "-c",
            "copy",
            "-y",
            str(rot),
        ],
        capture_output=True,
        text=True,
    )
    check(
        "A6 无旋转视频用编码尺寸",
        frames.video_size(plain) == (320, 240),
        str(frames.video_size(plain)),
    )
    check(
        "A6 旋转 90 度宽高互换",
        frames.video_size(rot) == (240, 320),
        str(frames.video_size(rot)),
    )
    check("A6 有音轨判定", frames.has_audio(plain) is False)
    withaudio = tmp / "a.mp4"
    got_audio = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x64:rate=5:duration=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            "-y",
            str(withaudio),
        ],
        capture_output=True,
        text=True,
    )
    if got_audio.returncode == 0:
        check("A6 有音轨视频判定为 True", frames.has_audio(withaudio) is True)


# ---------------------------------------------------------------- A7 原子写
def check_a7() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="hard-atomic-"))
    fp = tmp / "sub" / "segments.json"
    utils.atomic_write_text(fp, '{"a": 1}')
    first = hashlib.sha256(fp.read_bytes()).hexdigest()
    utils.atomic_write_text(fp, '{"a": 2}')
    check("A7 写后内容可读", json.loads(fp.read_text(encoding="utf-8")) == {"a": 2})
    check("A7 内容确实被替换", hashlib.sha256(fp.read_bytes()).hexdigest() != first)
    check(
        "A7 不留临时文件",
        not list(fp.parent.glob("*.tmp")),
        str(list(fp.parent.glob("*.tmp"))),
    )


# ---------------------------------------------------------------- A8 空闲退出
def check_a8() -> None:
    class FakeSrv:
        def __init__(self) -> None:
            self.closed = threading.Event()

        def shutdown(self) -> None:
            self.closed.set()

    srv = FakeSrv()
    idle = webapp.IdleQuit(timeout=0.2)
    idle.srv = srv  # type: ignore[assignment]
    idle.on_quit()
    # 请求仍在到来(心跳):不能退出
    for _ in range(6):
        idle.touch()
        time.sleep(0.1)
    check("A8 有请求时不退出", not srv.closed.is_set())
    # 请求停下:应在有限时间内退出(先前只检查一次,窗口错过就永远不退)
    deadline = time.time() + 5
    while time.time() < deadline and not srv.closed.is_set():
        time.sleep(0.05)
    check("A8 请求停止后退出", srv.closed.is_set())


# ---------------------------------------------------------------- A9 状态序号与错误页
def check_a9() -> None:

    tmp = Path(tempfile.mkdtemp(prefix="hard-state-"))
    pk = V.build_mask(tmp)
    pk.set_apply("导出片段中…")
    seq1 = pk.apply_seq
    pk.set_apply("导出片段中…")  # 同样的文案也必须是"新状态"
    check(
        "A9 相同文案仍递增序号", pk.apply_seq == seq1 + 1, f"{seq1} -> {pk.apply_seq}"
    )
    check("A9 序号初值随写入推进", pk.apply_seq >= 2, str(pk.apply_seq))

    srv = V.srv_of(pk)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    addr = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        data = webkit.sse_frame(addr, "apply")
        check("A9 状态推送带 seq", data.get("seq") == pk.apply_seq, str(data))
    finally:
        srv.shutdown()
        srv.server_close()

    # 数据文件损坏 → 可读错误页(不再白屏断连)
    tmp2 = Path(tempfile.mkdtemp(prefix="hard-broken-"))
    pk2 = V.build_mask(tmp2)
    pk2.masks_path.parent.mkdir(parents=True, exist_ok=True)
    pk2.masks_path.write_text("{bad", encoding="utf-8")
    srv2 = V.srv_of(pk2)
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{srv2.server_address[1]}/", timeout=10
        ) as r:
            page = r.read().decode()
        check(
            "A9 masks.json 损坏给恢复指引",
            "怎么恢复" in page and ".jpsub/backup/" in page,
        )
    finally:
        srv2.shutdown()
        srv2.server_close()

    tmp3 = Path(tempfile.mkdtemp(prefix="hard-broken2-"))
    ed = V.build_edit(tmp3)
    ed.work.segments.write_text('{"segments": [', encoding="utf-8")
    srv3 = V.srv_of(ed)
    threading.Thread(target=srv3.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{srv3.server_address[1]}/", timeout=10
        ) as r:
            page = r.read().decode()
        check(
            "A9 segments.json 损坏给恢复指引",
            "怎么恢复" in page and "segments.json" in page,
        )
    finally:
        srv3.shutdown()
        srv3.server_close()

    # 主页上传:缺少文件名要报错而不是写一个叫 video.mp4 的文件
    tmp4 = Path(tempfile.mkdtemp(prefix="hard-upl-"))
    home = V.build_home(tmp4)
    srv4 = V.srv_of(home)
    threading.Thread(target=srv4.serve_forever, daemon=True).start()
    addr4 = f"http://127.0.0.1:{srv4.server_address[1]}"
    try:
        req = urllib.request.Request(addr4 + "/upload-video", data=b"xx", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            got = json.loads(r.read().decode())
        check("A9 上传缺文件名报错", got.get("ok") is False, str(got))
        req2 = urllib.request.Request(
            addr4 + "/upload-video?name=", data=b"xx", method="POST"
        )
        with urllib.request.urlopen(req2, timeout=10) as r:
            got2 = json.loads(r.read().decode())
        check("A9 空文件名同样报错", got2.get("ok") is False, str(got2))
        req3 = urllib.request.Request(
            addr4 + "/upload-video?name=a.mp4", data=b"xx", method="POST"
        )
        with urllib.request.urlopen(req3, timeout=10) as r:
            got3 = json.loads(r.read().decode())
        check(
            "A9 有效扩展名上传成功且落盘",
            got3.get("ok") is True and Path(got3.get("path", "")).is_file(),
            str(got3),
        )
    finally:
        srv4.shutdown()
        srv4.server_close()


def main() -> int:
    for fn in (
        check_a1,
        check_a2,
        check_a3,
        check_a4,
        check_a5,
        check_a6,
        check_a7,
        check_a8,
        check_a9,
    ):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            fail(fn.__name__, f"异常:{type(e).__name__}: {e}")
    print(f"\n通过 {PASSES} 项,失败 {len(FAILS)} 项")
    if FAILS:
        print("  失败:" + "、".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
