"""验收检查:主页关闭页面/子进程退出不联动退出,以及字幕时间轴(帧编号/切分/单调)。

用法: ``.venv/bin/python tests/verify_home_timeline.py``;全部通过时退出码 0。
历史说明:本脚本原先还验证「最后一个主页页面关闭即退出」的页面注册 + 空闲退出特性
(/page-open 注册、宽限期重新注册)。该特性已废弃,旧的 /page-close 也已删除:关页信号
统一为 ``POST /quit {"from":"pagehide"}`` 且主页明确忽略,程序仅在网页「退出程序」按钮或
Ctrl+C 时结束;故这里改为验证当前设计(关闭页面不退出),不再断言 /page-open。
「退出程序」按钮会终止进程,单独由 Verifier 验证,不含在本脚本内。
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

# 验收启动的主页会写日志:强制指到临时目录(外部设的也不行),跑完删掉
_LOG_DIR = harness.scratch(prefix="jpsub_logs_")
os.environ["JPSUB_LOG_DIR"] = _LOG_DIR
atexit.register(shutil.rmtree, _LOG_DIR, ignore_errors=True)

import itertools

from PIL import Image

from jpsub import home as home_mod
from jpsub import pipeline, segment, utils
from jpsub.ocr import BaiduOcrEngine as E


def check_marker_font() -> str:
    """A6/A15:候选字体全不可用时仍为 j>0 的帧绘制编号(不抛异常)。"""
    # 候选字体表已收进 utils.marker_font(marker_font 只是转调),patch 那一份才生效
    saved = utils.MARKER_FONTS
    utils.MARKER_FONTS = ("/nonexistent/font-a.ttf", "/nonexistent/font-b.ttf")
    try:
        assert E.marker_font(34) is not None, "字体回退返回 None"
        eng = E.__new__(E)
        h, sep = 60, E.SEP
        imgs = [Image.new("RGB", (200, h), (30, 30, 30)) for _ in range(3)]
        canvas = eng.stitch(imgs, 200, h)
    finally:
        utils.MARKER_FONTS = saved

    def white(j: int) -> int:
        top = j * (h + sep)
        raw = canvas.crop((0, top, 200, top + sep)).tobytes()
        return sum(
            1
            for k in range(0, len(raw), 3)
            if raw[k] > 150 and raw[k + 1] > 150 and raw[k + 2] > 150
        )

    assert white(1) > 0 and white(2) > 0, "第 1/2 帧分隔带无编号像素"
    assert white(0) == 0, "第 0 帧分隔带不应有编号"
    return "第 1、2 帧绘制出编号像素,第 0 帧无编号"


def check_marker_split() -> str:
    """A7/A16:无位置版接口无编号返回时不被采用,换下一个接口。"""
    saved_eps, saved_ex = E._BATCH_ENDPOINTS, E._exhausted
    E._exhausted = set()
    E._BATCH_ENDPOINTS = (("accurate_basic", False), ("general_basic", False))
    try:
        eng = E.__new__(E)
        eng._save_state = lambda *a, **k: None
        calls: list[str] = []
        canvas = Image.new("RGB", (200, 240), (0, 0, 0))

        def no_marker(endpoint, b64):
            calls.append(endpoint)
            return {"words_result": [{"words": "メロス"}, {"words": "走れ"}]}

        eng._call = no_marker
        try:
            eng._run_stitched(canvas, 4, 60)
        except RuntimeError:
            pass
        else:
            raise AssertionError("无编号的切分结果被采用")
        assert calls == ["accurate_basic", "general_basic"], calls

        calls.clear()

        def second_ok(endpoint, b64):
            calls.append(endpoint)
            if endpoint == "accurate_basic":
                return {"words_result": [{"words": "メロス"}]}  # 无编号:应被拒绝
            return {"words_result": [{"words": "1"}, {"words": "走れ"}]}

        eng._call = second_ok
        out = eng._run_stitched(canvas, 4, 60)
        assert calls == ["accurate_basic", "general_basic"], calls
        assert out[0] == "" and out[1] == "走れ", out
    finally:
        E._BATCH_ENDPOINTS, E._exhausted = saved_eps, saved_ex
    return "无编号返回被拒绝并降级到下一接口,编号返回正确切分"


def check_timeline() -> str:
    """A8/A17:修复后的各帧文本构建段,起点严格递增、首段为 0、不被压缩。"""
    frame_dur = 0.5
    n = 40
    timed = [(round(i * frame_dur, 3), f"第{i}句。次{i}。") for i in range(n)]
    segs = segment.build_segments(timed, frame_dur=frame_dur)
    assert segs and segs[0].start == 0, segs[:1]

    from jpsub import handoff

    screens = [handoff.Screen(s.start, s.end, [s], text=s.text) for s in segs]
    pipeline.expand_long_screens(screens)
    expanded = handoff.flatten(screens)
    starts = [round(s.start, 3) for s in expanded]
    assert starts[0] == 0, starts[:3]
    assert all(b > a for a, b in itertools.pairwise(starts)), "段起点未严格递增"
    assert expanded[-1].end >= (n - 2) * frame_dur, (
        f"时间轴被压缩:末段 end={expanded[-1].end}"
    )
    return f"{len(expanded)} 段起点严格递增,首段 0,末段 end={expanded[-1].end}"


def check_page_close_ignored() -> str:
    """关页信号、多次关页信号、launch 型子进程退出,都不联动主页退出。

    关页信号现在是 ``POST /quit {"from":"pagehide"}``(主页一律忽略);旧的
    ``/page-close`` 已删除,这里顺带断言它真的不在了。
    """
    tmp = harness.scratch(prefix="jpsub-home-check-")
    h = home_mod.Home(Path(tmp))
    addr = f"http://127.0.0.1:{h.srv.server_address[1]}"
    threading.Thread(
        target=lambda: h.srv.serve_forever(poll_interval=0.05), daemon=True
    ).start()

    def get(path: str):
        with urllib.request.urlopen(addr + path, timeout=5) as r:
            return r.status, r.read()

    def post(path: str, payload: dict | None = None) -> int:
        data = json.dumps(payload or {}).encode()
        req = urllib.request.Request(
            addr + path,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                r.read()
                return r.status
        except urllib.error.HTTPError as e:
            e.read()
            return e.code

    def alive() -> bool:
        try:
            return get("/ping")[0] == 200
        except Exception:  # noqa: BLE001
            return False

    try:
        assert alive(), "服务未启动"
        assert get("/ping?page=p1&t=1")[0] == 200, "心跳请求异常"

        # 关闭一个页面:主页忽略 from=pagehide,程序继续服务
        assert post("/quit", {"from": "pagehide"}) == 200, "关页信号被拒"
        assert not getattr(h.app, "quitting", False), "关页信号排上了退出"
        assert alive(), "关闭页面后主页退出了"
        assert get("/ping?page=p2&t=2")[0] == 200, "关闭页面后心跳异常"

        # 连续多次关页信号(多开/刷新场景)同样不退出
        for _ in range(3):
            assert post("/quit", {"from": "pagehide"}) == 200, "关页信号被拒"
        assert not getattr(h.app, "quitting", False), "多次关页信号排上了退出"
        assert alive(), "多次页面关闭信号后主页退出了"

        # 旧的 /page-close 已删除(统一为 /quit + JSON 来源)
        assert post("/page-close") == 404, "旧端点 /page-close 仍然存在"

        # launch 型子进程(编辑页/打码页)退出不联动主页
        idx = h.spawn("测试编辑页", [sys.executable, "-c", "pass"], kind="launch")
        h.spawn(
            "测试打码页",
            [sys.executable, "-c", "import sys; sys.exit(3)"],
            kind="launch",
        )
        end = time.time() + 5
        while time.time() < end and h.jobs[idx]["st"] != "done":
            time.sleep(0.05)
        assert alive(), "launch 子进程退出后主页退出了"
        assert h.jobs[idx]["st"] == "done", h.jobs[idx]
        return json.dumps({"jobs": len(h.jobs)})
    finally:
        h.srv.shutdown()
        h.srv.server_close()


CHECKS = (
    ("marker-font-fallback", check_marker_font),
    ("marker-split-fallback", check_marker_split),
    ("monotonic-timeline", check_timeline),
    ("page-close-ignored", check_page_close_ignored),
)


def main() -> int:
    failed = 0
    for name, fn in CHECKS:
        try:
            note = fn()
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {e}")
        else:
            print(f"OK {name}: {note}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
