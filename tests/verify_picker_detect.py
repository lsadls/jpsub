"""选取器自动检测验收:页面分组、/detect 端点、增量并入、失败与互斥。

用法:`.venv/bin/python tests/verify_picker_detect.py [--only <group>]`

全程在进程内起 `_Picker` 的 HTTP 服务(不开浏览器、不跑真实检测):
检测函数用替身,只验证选取器的调用与状态传递。
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness
import webkit

sys.path.insert(0, str(ROOT))

passed = 0
failed = 0
failures: list[str] = []


def ok(name: str) -> None:
    global passed
    passed += 1
    print(f"[ok  ] {name}")


def fail(name: str, detail: str = "") -> None:
    global failed
    failed += 1
    failures.append(name)
    print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        ok(name)
    else:
        fail(name, detail)


def fetch(addr: str, path: str, body: bytes | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(
        addr + path,
        data=body,
        headers={"Content-Type": "application/json"} if body else {},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def fetch_json(addr: str, path: str, body: dict | None = None) -> dict:
    _status, data = fetch(
        addr, path, json.dumps(body).encode() if body is not None else None
    )
    return json.loads(data)


class Picker:
    """进程内选取器(与 verify_webapp 的 build_mask 同构,但视频自造)。"""

    def __init__(self, tmp: Path):
        from jpsub import mask as mask_mod
        from jpsub import workdir

        self.video = tmp / "clip.mp4"
        self.video.write_bytes(b"")  # 只做端点验证,不解码
        self.masks = tmp / "maskwork" / ".jpsub" / "masks.json"
        self.masks.parent.mkdir(parents=True, exist_ok=True)
        self.mod = mask_mod
        # 选取器构造会调 ffprobe 读时长/尺寸,替身掉
        self._real_size = mask_mod.video_size
        self._real_dur = mask_mod.video_duration
        mask_mod.video_size = lambda _v: (320, 180)
        mask_mod.video_duration = lambda _v: 5.0
        try:
            self.p = mask_mod._Picker(
                self.video, self.masks, workdir.WorkDir.at(self.masks.parent.parent)
            )
        finally:
            mask_mod.video_size = self._real_size
            mask_mod.video_duration = self._real_dur
        self.addr = f"http://127.0.0.1:{self.p.srv.server_address[1]}"
        self._t = threading.Thread(
            target=lambda: self.p.srv.serve_forever(poll_interval=0.05), daemon=True
        )
        self._t.start()

    def close(self) -> None:
        self.p.srv.shutdown()
        self.p.srv.server_close()

    def wait_done(self, timeout: float = 5.0) -> dict:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            st = webkit.sse_frame(self.addr, "detect")
            if st["done"]:
                return st
            time.sleep(0.02)
        return webkit.sse_frame(self.addr, "detect")


def mask_entry(start: float, x: int = 10) -> object:
    from jpsub.masks import MaskEntry

    return MaskEntry(start, start + 1.0, x, 20, 40, 30, "color:000000", 1.0)


# ---- A1:页面分组 ----


def check_page() -> None:
    tmp = Path(harness.scratch(prefix="picker-"))
    pk = Picker(tmp)
    try:
        status, html = fetch(pk.addr, "/")
        page = html.decode("utf-8")
        check("A1 GET / 200", status == 200, str(status))
        js = fetch(pk.addr, "/web/mask.js")[1].decode("utf-8")
        page_all = page + js
        for token in ("自动检测", "自动去人", "敏感词打码", "autopeople", "autosens"):
            check(f"A1 页面含 {token}", token in page_all)
        check(
            "A1 分组位置:效果 < 自动检测 < 保存与应用",
            page.index("效果(拖框新增")
            < page.index("自动检测")
            < page.index("保存与应用"),
        )
        check("A1 提示文案", "结果并入列表" in page)
        # 前端轮询逻辑存在
        check("A1 前端调用 /detect", "'/detect'" in page_all or '"/detect"' in page_all)
        js = fetch(pk.addr, "/web/mask.js")[1].decode("utf-8")
        page_all = page + js
        check("A1 前端订阅 detect 通道", "subscribe('detect'" in js)
        check("A1 前端不再轮询 /detect-status", "/detect-status" not in page_all)
        # 既有分组仍在
        for token in ("时间与定位", "导出片段", "还原改动", "应用打码"):
            check(f"A1 既有控件 {token} 仍在", token in page)
    finally:
        pk.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A2:端点 ----


def check_endpoint() -> None:
    tmp = Path(harness.scratch(prefix="picker-"))
    pk = Picker(tmp)
    real = pk.mod.deman.detect_masks
    gate = threading.Event()
    calls: list[tuple] = []

    def fake(video, fps=1.0, show_progress=True):
        calls.append((video, fps, show_progress))
        gate.wait(5)
        return [mask_entry(1.0), mask_entry(3.0, x=50)]

    pk.mod.deman.detect_masks = fake
    try:
        r = fetch_json(pk.addr, "/detect", {"mode": "auto"})
        check("A2 POST /detect 立即返回 ok", r.get("ok") is True, str(r))
        st0 = webkit.sse_frame(pk.addr, "detect")
        check("A2 预置文案按 mode", st0["msg"] == "自动去人检测中…", st0["msg"])
        st = webkit.sse_frame(pk.addr, "detect")
        check("A2 检测中 busy=true", st["busy"] is True, str(st))
        check("A2 检测中 done=false", st["done"] is False, str(st))
        check("A2 检测中文案", "自动去人" in st["msg"], st["msg"])
        check("A2 检测中 items 为空", st["items"] == [], str(st["items"]))

        gate.set()
        st = pk.wait_done()
        check("A2 结束后 done=true", st["done"] is True, str(st))
        check("A2 结束后 busy=false", st["busy"] is False, str(st))
        check("A2 文案含检出数", "检出 2 条" in st["msg"], st["msg"])
        check("A2 检出 2 条", len(st["items"]) == 2, str(st["items"]))
        keys = {"start", "end", "x", "y", "w", "h", "effect", "vol"}
        check(
            "A2 条目字段与 masks.json 同构",
            all(set(it) == keys for it in st["items"]),
            str([sorted(it) for it in st["items"]]),
        )
        check(
            "A2 条目值正确",
            st["items"][0]["x"] == 10 and st["items"][1]["x"] == 50,
            str(st["items"]),
        )
        check("A2 检测调用参数", calls == [(pk.video, 1.0, False)], str(calls))
        # 与直接调用 deman 的结果一致
        pk.mod.deman.detect_masks = lambda *a, **k: [
            mask_entry(1.0),
            mask_entry(3.0, x=50),
        ]
        direct = [
            m.__dict__ for m in pk.mod.deman.detect_masks(pk.video, show_progress=False)
        ]
        fetch_json(pk.addr, "/detect", {"mode": "auto"})
        st = pk.wait_done()
        check(
            "A2 与直接调用一致",
            [dict(it) for it in st["items"]] == direct,
            f"{st['items']} != {direct}",
        )

        # 非法 JSON 不再断开连接
        status, data = fetch(pk.addr, "/detect", b"{not json")
        check("A2 非法 JSON 有响应", status == 200, str(status))
        r = json.loads(data)
        check("A2 非法 JSON 返回 ok=false", r.get("ok") is False, str(r))
        check("A2 非法 JSON 有 err 文案", "不是合法 JSON" in str(r.get("err")), str(r))

        # 非法 mode
        r = fetch_json(pk.addr, "/detect", {"mode": "nope"})
        check("A2 非法 mode 返回 ok=false", r.get("ok") is False, str(r))
        check("A2 非法 mode 有 err 文案", "未知检测模式" in str(r.get("err")), str(r))
        st = webkit.sse_frame(pk.addr, "detect")
        check("A2 非法 mode 不启动线程", st["busy"] is False, str(st))
    finally:
        pk.mod.deman.detect_masks = real
        pk.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A2b:sensitive 模式真实路径 ----


def check_sensitive_mode() -> None:
    """sensitive 分支要读回 detect() 写出的文件,不能只看端点。"""
    from jpsub import sensitive as sens

    tmp = Path(harness.scratch(prefix="picker-"))
    pk = Picker(tmp)
    real = sens.detect
    out = tmp / "maskwork" / ".jpsub" / "masks.sensitive.json"

    def fake(video, work=None, **kw):
        pk.mod.save_masks([mask_entry(2.5, x=33)], out)
        return out

    sens.detect = fake
    try:
        r = fetch_json(pk.addr, "/detect", {"mode": "sensitive"})
        check("A2 sensitive 端点启动", r.get("ok") is True, str(r))
        st = pk.wait_done()
        check(
            "A2 sensitive 检出并入",
            len(st["items"]) == 1 and st["items"][0]["x"] == 33,
            str(st["items"]),
        )
        check(
            "A2 sensitive 文案",
            "敏感词打码" in st["msg"] or "检出 1 条" in st["msg"],
            st["msg"],
        )
        check("A2 sensitive 不写 masks.json", not pk.masks.exists())
    finally:
        sens.detect = real
        pk.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A3:增量并入 ----


def check_incremental() -> None:
    tmp = Path(harness.scratch(prefix="picker-"))
    pk = Picker(tmp)
    real = pk.mod.deman.detect_masks
    existing = mask_entry(0.0, x=99)
    pk.mod.save_masks([existing], pk.masks)
    pk.mod.deman.detect_masks = lambda *a, **k: [mask_entry(2.0, x=7)]
    try:
        before = pk.masks.read_bytes()
        boot = fetch_json(pk.addr, "/api/boot")
        check(
            "A3 初始条目由 /api/boot 提供",
            any(m.get("x") == 99 for m in boot.get("masks", [])),
            str(boot.get("masks"))[:200],
        )
        fetch_json(pk.addr, "/detect", {"mode": "auto"})
        st = pk.wait_done()
        check(
            "A3 items 只含本次检出",
            len(st["items"]) == 1 and st["items"][0]["x"] == 7,
            str(st["items"]),
        )
        check(
            "A3 items 不含已有条目",
            all(it["x"] != 99 for it in st["items"]),
            str(st["items"]),
        )
        merged = [dict(m.__dict__) for m in pk.mod.parse_masks(pk.masks)]
        merged.extend(st["items"])  # 前端等价逻辑:masks.push(it)
        check("A3 合并后长度 = 已有 + 检出", len(merged) == 2, str(merged))
        check(
            "A3 合并后顺序:已有在前",
            merged[0]["x"] == 99 and merged[1]["x"] == 7,
            str(merged),
        )
        check("A3 检测不写盘", pk.masks.read_bytes() == before)
        check("A3 masks.json 仍只有 1 条", len(pk.mod.parse_masks(pk.masks)) == 1)
        # 页面把 items 追加到 masks 末尾(等价逻辑)
        js = fetch(pk.addr, "/web/mask.js")[1].decode("utf-8")
        check("A3 前端追加到 masks", "masks.push(it)" in js)
    finally:
        pk.mod.deman.detect_masks = real
        pk.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A4:失败路径 ----


def check_failure() -> None:
    tmp = Path(harness.scratch(prefix="picker-"))
    pk = Picker(tmp)
    real_auto = pk.mod.deman.detect_masks
    try:

        def boom(*a, **k):
            raise RuntimeError("肤色检测炸了")

        pk.mod.deman.detect_masks = boom
        fetch_json(pk.addr, "/detect", {"mode": "auto"})
        st = pk.wait_done()
        check("A4 异常时 msg 含失败", "失败" in st["msg"], st["msg"])
        check("A4 异常时含原因", "肤色检测炸了" in st["msg"], st["msg"])
        check("A4 异常时 done=true", st["done"] is True, str(st))
        check("A4 异常时 busy=false", st["busy"] is False, str(st))
        check("A4 服务仍可用", fetch(pk.addr, "/")[0] == 200)

        # sensitive 的 SystemExit(缺词表等配置错误)
        from jpsub import sensitive as sens

        real_sens = sens.detect
        try:

            def sexit(*a, **k):
                raise SystemExit("错误:找不到敏感词表。")

            sens.detect = sexit
            fetch_json(pk.addr, "/detect", {"mode": "sensitive"})
            st = pk.wait_done()
            check("A4 SystemExit 时 msg 含失败", "失败" in st["msg"], st["msg"])
            check("A4 SystemExit 时含原因", "找不到敏感词表" in st["msg"], st["msg"])
            check("A4 SystemExit 时 done=true", st["done"] is True, str(st))
            check("A4 SystemExit 后服务可用", fetch(pk.addr, "/")[0] == 200)
        finally:
            sens.detect = real_sens
    finally:
        pk.mod.deman.detect_masks = real_auto
        pk.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A5:互斥 ----


def check_busy() -> None:
    tmp = Path(harness.scratch(prefix="picker-"))
    pk = Picker(tmp)
    real = pk.mod.deman.detect_masks
    gate = threading.Event()
    calls: list[int] = []

    def slow(*a, **k):
        calls.append(1)
        gate.wait(5)
        return [mask_entry(1.0)]

    pk.mod.deman.detect_masks = slow
    try:
        fetch_json(pk.addr, "/detect", {"mode": "auto"})
        r = fetch_json(pk.addr, "/detect", {"mode": "auto"})
        check("A5 第二次返回 ok=false", r.get("ok") is False, str(r))
        check("A5 第二次 err 文案", "已有检测进行中" in str(r.get("err")), str(r))
        st = webkit.sse_frame(pk.addr, "detect")
        check("A5 busy 仍为 true", st["busy"] is True, str(st))
        gate.set()
        pk.wait_done()
        check("A5 只启动一个线程", calls == [1], str(calls))
        # 结束后可以再检测
        gate.set()
        r = fetch_json(pk.addr, "/detect", {"mode": "auto"})
        check("A5 结束后可再次检测", r.get("ok") is True, str(r))
        pk.wait_done()
    finally:
        pk.mod.deman.detect_masks = real
        pk.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A6:回归 ----


def check_regression() -> None:
    import subprocess

    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "py_compile",
            *map(str, sorted((ROOT / "jpsub").glob("*.py"))),
        ],
        capture_output=True,
        text=True,
    )
    check("A6 py_compile 全模块", r.returncode == 0, r.stderr[-300:])
    # 不再嵌套跑别的验收脚本(整跑由 tests/run_all.py 负责,嵌套会重复跑);
    # 改为证明这些脚本都在 precommit 映射里,改对应模块时一定会跑。
    for script in ("verify_webapp.py", "verify_port_tools.py", "verify_deman_split.py"):
        check(
            f"A6 {script} 由 precommit 映射驱动",
            (ROOT / "tests" / script).is_file() and bool(harness.triggers(script)),
            "脚本不存在或映射缺失",
        )
    # 命令行 --auto / --sensitive 分支未改:仍走原函数
    mtext = (ROOT / "jpsub" / "cli.py").read_text(encoding="utf-8")
    check("A6 cli --auto 仍调 deman.detect_masks", "detect_masks" in mtext)
    check("A6 cli --sensitive 仍调 sensitive.detect", "sensitive.detect(" in mtext)


# ---- A7:文档 ----


def check_docs() -> None:
    md = (ROOT / "archive" / "mask.md").read_text(encoding="utf-8")
    for token in ("自动检测", "自动去人", "敏感词打码"):
        check(f"A7 archive/mask.md 含 {token}", token in md)
    check(
        "A7 archive/mask.md 措辞:不写 masks.json 而非不写盘",
        "不写 `masks.json`" in md and "检测**不写盘**" not in md,
    )
    check(
        "A7 archive/mask.md 说明敏感词分支会留 masks.sensitive.json",
        "masks.sensitive.json" in md,
    )
    cl = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    check("A7 CHANGELOG 记录自动检测", "自动检测" in cl)
    check(
        "A7 CHANGELOG 只有一个 Unreleased 块",
        cl.count("## [Unreleased]") == 1,
        str(cl.count("## [Unreleased]")),
    )


def main() -> int:
    only = None
    argv = sys.argv[1:]
    if "--only" in argv:
        only = argv[argv.index("--only") + 1]
    groups = {
        "page": [check_page],
        "endpoint": [check_endpoint, check_sensitive_mode],
        "incremental": [check_incremental],
        "failure": [check_failure],
        "busy": [check_busy],
        "regression": [check_regression],
        "docs": [check_docs],
    }
    for name, fns in groups.items():
        if only and name != only:
            continue
        for fn in fns:
            fn()
    print(f"\n通过 {passed} 项,失败 {failed} 项")
    if failures:
        print("  失败:" + "、".join(failures))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
