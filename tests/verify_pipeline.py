"""验收检查:pipeline module 的请求对象接口与阶段实现。

用法: ``.venv/bin/python tests/verify_pipeline.py``;全部通过时退出码 0。
覆盖 brief 的 A1-A7:
- A1 请求对象 + 阶段入口齐全,pipeline 不依赖 argparse / 不 import cli;
- A2 home.py / edit.py 不再经命令行解析与 cli 阶段私有函数;
- A3 进程内 pipeline.render(RenderRequest) 直接产出 ASS;
- A4 ASS / BCC 与重构前捕获的 golden 逐字节相同;
- A5 status / render 子命令的退出码与 stdout 与 golden 一致;
- A6 已有 screens.json 时不调用 OCR 引擎,force=True 时才调用;
- A7 全包 py_compile 通过,且既有验收脚本仍通过;
- A8 translate 缺 work 时按视频推断工作目录(主页「翻译(run)」只带视频路径);
- A9 OCR 失败时保留已有 screens.json 原文(不用陈旧缓存覆盖)。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import itertools

import harness

from jpsub import pipeline, segment, settings, webapp

FIX = ROOT / "tests" / "fixtures" / "pipeline_golden"
WORK_NAME = "golden_case_sm12345"  # 条目名:渲染产物应为 golden_case.ass
PY = sys.executable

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


def _make_work() -> Path:
    """按 golden 捕获时的布局铺一个工作目录。"""
    tmp = Path(harness.scratch(prefix="jpsub_pipeline_"))
    work = tmp / WORK_NAME
    hidden = work / ".jpsub"
    hidden.mkdir(parents=True)
    for name in ("screens.json", "cache.json", "style.json"):
        shutil.copy2(FIX / name, hidden / name)
    shutil.copy2(FIX / "info.txt", work / "info.txt")
    return work


def _run_cli(*argv: str) -> tuple[int, str]:
    """跑一次命令行入口,返回 (退出码, stdout)。"""
    code = "import sys; from jpsub.cli import main; main(sys.argv[1:])"
    p = subprocess.run(
        [PY, "-c", code, *argv], capture_output=True, text=True, cwd=ROOT
    )
    return p.returncode, p.stdout


def check_a1_interface() -> None:
    src = (ROOT / "jpsub" / "pipeline.py").read_text(encoding="utf-8")
    for name in (
        "class ExtractRequest",
        "class TranslateRequest",
        "class RenderRequest",
        "class RunRequest",
        "def extract(",
        "def translate(",
        "def render(",
        "def run(",
    ):
        check(f"A1 声明 {name}", name in src)
    check("A1 不 import argparse", "import argparse" not in src)
    check("A1 不出现 parse_args", "parse_args" not in src)
    check("A1 不读 args.* 属性", "args." not in src)
    # 依赖方向:pipeline 不能反向依赖 cli(否则 stage 与 adapter 又会缠在一起)
    p = subprocess.run(
        [
            PY,
            "-c",
            "import sys, jpsub.pipeline;print('jpsub.cli' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    check("A1 pipeline 不间接导入 cli", p.stdout.strip() == "False", p.stdout.strip())


def check_a2_callers() -> None:
    for mod in ("home.py", "edit.py"):
        src = (ROOT / "jpsub" / mod).read_text(encoding="utf-8")
        for bad in ("parse_args(", "cli._extract", "cli._translate", "cli._render"):
            check(f"A2 {mod} 不含 {bad}", bad not in src)


def check_a3_a4_golden() -> None:
    work = _make_work()
    try:
        out = pipeline.render(pipeline.RenderRequest(work=work, quiet=True))
        check("A3 进程内渲染产出 ASS", out == work / "golden_case.ass", str(out))
        check(
            "A3 ASS 文件已落盘",
            out.is_file() and out.stat().st_size > 0,
            str(out),
        )
        check(
            "A4 ASS 与 golden 逐字节相同",
            out.read_bytes() == (FIX / "expected.ass").read_bytes(),
        )
        bcc = pipeline.render(pipeline.RenderRequest(work=work, bcc=True, quiet=True))
        check("A4 BCC 路径", bcc == work / "golden_case.bcc", str(bcc))
        check(
            "A4 BCC 与 golden 逐字节相同",
            bcc.read_bytes() == (FIX / "expected.bcc").read_bytes(),
        )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def check_a5_commands() -> None:
    """status / render / render --bcc 的退出码与 stdout 与重构前一致。"""
    expected = json.loads((FIX / "expected_commands.json").read_text(encoding="utf-8"))
    work = _make_work()
    try:
        for key, argv in (
            ("status", ("status", str(work))),
            ("render", ("render", str(work))),
            ("bcc", ("render", str(work), "--bcc")),
        ):
            code, out = _run_cli(*argv)
            want = expected[key]
            # 耗时非确定(同一命令两次跑必然不同),比对前替换成占位符,
            # golden 仍锁住结论文字与顺序
            got = re.sub(r"\d+\.\d+s", "<T>s", out).replace(str(work), "<WORK>")
            check(f"A5 {key} 退出码 {want['exit']}", code == want["exit"], str(code))
            check(
                f"A5 {key} stdout 与 golden 相同",
                got == want["stdout"],
                f"got={got!r}",
            )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


class _FakeEngine:
    """假 OCR 引擎:只数调用次数,返回空文本(无字画面)。"""

    def __init__(self) -> None:
        self.calls = 0

    def run(self, path: Path) -> str:
        self.calls += 1
        return ""


CLIP_FIXTURE = ROOT / "tests" / "fixtures" / "webapp_golden" / "mask" / "clip.mp4"


def _tiny_video(dirpath: Path) -> Path:
    """复制固化的 1.2 秒测试片,供 force 重跑真正走到抽帧/OCR(不再现场生成)。"""
    out = dirpath / "clip.mp4"
    shutil.copyfile(CLIP_FIXTURE, out)
    return out


def check_a6_skip_force() -> None:
    """已有 screens.json:不调引擎;force=True 才重新抽帧识别。"""
    work = _make_work()
    try:
        fake = _FakeEngine()
        pipeline.extract(
            pipeline.ExtractRequest(
                video=work / "missing.mp4", work=work, engine=fake, quiet=True
            )
        )
        check("A6 已有 screens.json 时不调用引擎", fake.calls == 0, str(fake.calls))
        check(
            "A6 跳过时沿用原 screens.json",
            "こんにちは、拓也です。"
            in (work / ".jpsub" / "screens.json").read_text(encoding="utf-8"),
        )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)

    tmp = Path(harness.scratch(prefix="jpsub_pipeline_force_"))
    try:
        video = _tiny_video(tmp)
        work = tmp / "clip_sm99999"
        fake = _FakeEngine()
        pipeline.extract(
            pipeline.ExtractRequest(
                video=video,
                work=work,
                fps=2,
                crop="0.25",
                engine=fake,
                force=True,
                quiet=True,
            )
        )
        check("A6 force=True 时调用引擎", fake.calls > 0, str(fake.calls))
        # 不只看文件在不在:假引擎返回空文本,所以正确产物是「空屏 + 落了 OCR 缓存」
        # (缓存里的几何必须是这次的 crop/fps,才说明 force 真重抽帧重识别了)
        from jpsub import workdir as _workdir

        out = work / ".jpsub" / "screens.json"
        cache_path = _workdir.WorkDir.at(work).ocr_cache
        cache = (
            json.loads(cache_path.read_text(encoding="utf-8"))
            if cache_path.is_file()
            else {}
        )
        frames = [k for k in cache if k != "__meta__"]
        geom = cache.get("__meta__", {}).get("geom", {})
        check(
            "A6 force=True 重抽帧重识别并落盘 OCR 缓存",
            bool(frames)
            and all(cache[k] == pipeline._NO_TEXT for k in frames)
            and geom.get("crop") == "0.25"
            and geom.get("fps") == 2,
            f"{geom} / {len(frames)} 帧 / {[cache[k] for k in frames][:2]}",
        )
        check(
            "A6 force=True 写出 screens.json(无字帧→空屏)",
            out.is_file()
            and json.loads(out.read_text(encoding="utf-8")).get("screens") == [],
            out.read_text(encoding="utf-8")[:200] if out.is_file() else "文件不存在",
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _BrokenEngine:
    """假 OCR 引擎:模拟识别失败,让 extract 走到异常路径。"""

    def run(self, path: Path) -> str:
        raise RuntimeError("模拟 OCR 失败")


def check_a8_translate_without_work() -> None:
    """translate 的 work 为空(主页「翻译(run)」的请求)时,按视频推工作目录。"""
    from jpsub import handoff

    work = _make_work()
    try:
        video = work / "golden_case.mp4"
        video.write_bytes(b"")
        seg = work / ".jpsub" / "screens.json"
        # 缓存里都有译文时 translate 不发 AI 请求,只把缺译文的段回填落盘
        # 打桩守卫:缓存没全覆盖时立刻失败,而不是读用户 .env 真发 AI 请求
        orig_ai = pipeline.ai.translate_texts_parallel

        def _no_ai(*a, **k):
            raise AssertionError("缓存未全覆盖:会真发 AI 请求")

        pipeline.ai.translate_texts_parallel = _no_ai
        try:
            out = pipeline.translate(pipeline.TranslateRequest(video=video, quiet=True))
        finally:
            pipeline.ai.translate_texts_parallel = orig_ai
        check("A8 缺 work 时按视频推工作目录", out == seg, str(out))
        flat = handoff.flatten(handoff.read_screens(seg))
        check(
            "A8 推断成功后缓存回填译文落盘",
            all(s.tr for s in flat),
            str([s.tr for s in flat]),
        )
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def check_a9_ocr_failure_keeps_segments() -> None:
    """--force 重跑时 OCR 失败:已有 screens.json 一字不改(覆盖=丢译文),且不留新备份。"""
    tmp = Path(harness.scratch(prefix="jpsub_pipeline_ocrfail_"))
    try:
        video = _tiny_video(tmp)
        work = tmp / "clip_sm88888"
        hidden = work / ".jpsub"
        hidden.mkdir(parents=True)
        seg = hidden / "screens.json"
        seg.write_text(
            json.dumps(
                {
                    "screens": [
                        {
                            "start": 0.0,
                            "end": 1.0,
                            "text": "原文",
                            "segments": [
                                {"start": 0.0, "end": 1.0, "text": "原文", "tr": "译文"}
                            ],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        before = seg.read_bytes()
        try:
            pipeline.extract(
                pipeline.ExtractRequest(
                    video=video,
                    work=work,
                    fps=2,
                    crop="0.25",
                    engine=_BrokenEngine(),
                    force=True,
                    quiet=True,
                )
            )
            raised = False
        except RuntimeError:
            raised = True
        check("A9 OCR 失败向上抛异常", raised)
        check("A9 失败后 screens.json 未被覆盖", seg.read_bytes() == before)
        check(
            "A9 失败时不写备份",
            not (hidden / "backup").exists(),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_a12_robustness() -> None:
    """A12 健壮性:缓存损坏不崩、折行不死循环、抽帧参数校验、路径穿越、打码小区域。"""
    import multiprocessing as _mp  # noqa: F401  (供 A12 多进程用例)

    from jpsub import ass, frames, home, subtitle
    from jpsub.cache import TranslationCache

    # 1) 缓存文件损坏(半截 JSON / 非 dict / 值非字符串)不得崩,按空缓存继续
    tmp = Path(harness.scratch(prefix="jpsub_a12_"))
    try:
        for i, content in enumerate(['{"a":"x"', "[]", "null", '{"a":1}', "不是JSON"]):
            cp = tmp / f"c{i}.json"
            cp.write_text(content, encoding="utf-8")
            try:
                c = TranslationCache(cp)
                check(f"A12 坏缓存不崩 #{i}", c.get("a") is None)
            except Exception as e:  # noqa: BLE001
                check(f"A12 坏缓存不崩 #{i}", False, f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 2) 折行:max_chars 极小时必须推进,不能死循环
    import signal as _signal

    def _alarm(_s, _f):
        raise TimeoutError

    old = _signal.signal(_signal.SIGALRM, _alarm)
    try:
        for text, mc in (("ーーーーー", 0.5), ("あ", 0.0), ("テスト", 0.0)):
            _signal.alarm(2)
            try:
                out = ass.wrap_line(text, mc)
                check(f"A12 折行不死循环 {text!r}", "".join(out) == text, str(out))
            except TimeoutError:
                check(f"A12 折行不死循环 {text!r}", False, "超时,死循环")
            finally:
                _signal.alarm(0)
    finally:
        _signal.signal(_signal.SIGALRM, old)
    check("A12 折行正常参数不变", ass.wrap_line("あ" * 10, 2.0) == ["ああ"] * 5)
    check("A12 折行不超宽", ass.wrap_line("あああ", 20) == ["あああ"])

    # 3) 抽帧参数校验:end<=start / 负数 start 提前报错,不交给 ffmpeg
    tmp2 = Path(harness.scratch(prefix="jpsub_a12f_"))
    try:
        vid = tmp2 / "v.mp4"
        vid.write_bytes(b"not-a-real-video")
        for label, kw in (
            ("start 为负", {"start": -2.0}),
            ("end 小于 start", {"start": 2.0, "end": 1.0}),
            ("end 等于 start", {"start": 1.0, "end": 1.0}),
        ):
            try:
                frames.extract_frames(vid, tmp2 / "out", fps=2.0, quiet=True, **kw)
                check(f"A12 抽帧校验 {label}", False, "未抛错")
            except ValueError:
                check(f"A12 抽帧校验 {label}", True)
            except Exception as e:  # noqa: BLE001
                check(
                    f"A12 抽帧校验 {label}",
                    False,
                    f"{type(e).__name__} 而非 ValueError",
                )
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    # 4) 主页 /del 的 name 不得穿越出 output 根
    root = Path(harness.scratch(prefix="jpsub_a12h_"))
    try:
        (root / "good").mkdir()
        for bad in ("..", "../victim", "/etc", "a/../../b"):
            p = home._work_of_name(root, bad)
            check(
                f"A12 列表名拒绝穿越 {bad!r}",
                p.resolve().parent == root.resolve() and not p.exists(),
                str(p),
            )
        check("A12 合法名仍可用", home._work_of_name(root, "good") == root / "good")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # 5) 无 BOM 的 UTF-16 字幕要能识别(否则导入 0 条)
    srt = "1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n"
    for enc in ("utf-16-le", "utf-16-be"):
        text, label = subtitle.decode_bytes(srt.encode(enc))
        parsed = subtitle.parse(text)
        check(
            f"A12 无 BOM {enc} 可解析",
            len(parsed.entries) == 1 and parsed.entries[0].text == "こんにちは",
            f"{label} {len(parsed.entries)} 条",
        )
    # 6) 打码小区域:swaprect 不得超出 crop 区域,源/目标坐标不得重合(等于没打乱)
    from jpsub.mask import build_filter
    from jpsub.masks import MaskEntry

    for w, h in ((4, 4), (6, 6), (10, 10), (12, 12), (40, 40)):
        f = build_filter([MaskEntry(0.0, 1.0, 10, 10, w, h, "blur:20")])[0]
        sws = [x for x in f.split(",") if x.startswith("swaprect=")]
        ok = True
        for item in sws:
            sw, sh, x1, y1, x2, y2 = (int(v) for v in item.split("=")[1].split(":"))
            if sw > w or sh > h or (x1, y1) == (x2, y2):
                ok = False
        check(f"A12 打码 {w}x{h} 换位参数合法", ok and bool(sws), str(sws[:2]))
    check(
        "A12 打码极小区域改用 drawbox",
        "drawbox=" in build_filter([MaskEntry(0.0, 1.0, 10, 10, 4, 4, "blur:20")])[0],
    )

    # 7) 长文拆句分时长:总和不变、句末标点是加权项、短句有最小时长兜底
    from jpsub.pipeline import _distribute_dur

    for parts, t0, t1 in (
        (["あああ。", "いいい。", "ううう。"], 0.0, 3.0),
        (["えっ。", "これはとても長い台詞です。"], 0.0, 4.0),
        (["え。", "あ。", "これはとても長い台詞です。"], 0.0, 3.0),
        (["a", "b", "c", "d"], 2.0, 2.4),
    ):
        durs = _distribute_dur(parts, t0, t1)
        check(
            f"A12 拆句时长总和守恒 {parts[0]!r}",
            abs(sum(durs) - (t1 - t0)) < 1e-6,
            f"{sum(durs):.6f} vs {t1 - t0}",
        )
        check(f"A12 拆句时长无负值 {parts[0]!r}", all(d >= 0 for d in durs), str(durs))
    # 句末标点让该句权重变大(同样字数下)
    d1 = _distribute_dur(["あああ", "いいい"], 0.0, 2.0)
    d2 = _distribute_dur(["あああ。", "いいい"], 0.0, 2.0)
    check("A12 句末标点加权生效", d2[0] > d1[0], f"{d1[0]:.3f} -> {d2[0]:.3f}")
    # 空/单句不崩
    check("A12 拆句时长空输入", _distribute_dur([], 0.0, 1.0) == [])
    check("A12 拆句时长零跨度", _distribute_dur(["a", "b"], 1.0, 1.0) == [0.0, 0.0])

    # 8) 模糊强度钳制:存值即生效值,且钳后半径一定合法
    from jpsub.mask import clamp_strength

    for w, h in ((2, 2), (4, 4), (6, 6), (10, 10), (20, 20), (200, 100), (1080, 1920)):
        r = clamp_strength(w, h, 58)
        # 半径 <2 时 build_filter 走 drawbox,不把 radius 交给 boxblur,
        # 所以极小区域允许 radius=1(仅作"有强度"的占位),只要不为负/不为 0
        check(
            f"A12 强度钳制 {w}x{h} 合法",
            1 <= r and (r < 2 or r <= min(w, h) // 2 - 1),
            f"radius={r}",
        )
    check("A12 强度钳制不小于原值上限", clamp_strength(1080, 1920, 10) == 10)
    # 上限只由区域尺寸决定:4000 见方最多 1999,但仍尊重用户输入(200)
    check("A12 强度钳制大区域尊重输入", clamp_strength(4000, 4000, 200) == 200)
    check("A12 强度钳制超尺寸被钳", clamp_strength(400, 400, 5000) == 199)
    # _clamp_blur 对非 blur 效果原样返回
    from jpsub.mask import _clamp_blur

    check(
        "A12 非模糊效果不被改写",
        _clamp_blur({"w": 10, "h": 10, "effect": "color:ff0000"}) == "color:ff0000",
    )
    # 异常强度输入不得产负/零半径(否则存进文件后行为与界面不符)
    for eff in ("blur", "blur:", "blur:abc", "blur:0", "blur:-5"):
        out = _clamp_blur({"w": 100, "h": 100, "effect": eff})
        radius = int(out.split(":")[1])
        check(f"A12 异常强度 {eff!r} 归一", 1 <= radius <= 49, out)
    check(
        "A12 异常强度不与尺寸冲突",
        _clamp_blur({"w": 20, "h": 20, "effect": "blur:999"}) == "blur:9",
    )
    check("A12 极小区域强度不为负", clamp_strength(1, 1, 20) >= 1)
    check("A12 零尺寸强度不为负", clamp_strength(0, 0, 20) >= 1)

    # 9) 拆句展开:极短段不得产生 0 时长条目,末句精确落在原段 end
    from jpsub import handoff as _handoff
    from jpsub.cache import TranslationCache
    from jpsub.pipeline import expand_long_segments
    from jpsub.segment import Segment

    c = TranslationCache(tmp / "expand.json")
    src = "あ。い。う。え。お。"
    parts = _handoff.split_sents(src)
    for p_ in parts:
        c.put(p_, "译")
    c.save()
    for span in (0.003, 0.05, 8.642):
        o, _n = expand_long_segments([Segment(1.234, 1.234 + span, src, tr="整")], c)
        check(
            f"A12 拆句 span={span} 无零时长",
            all(x.end > x.start for x in o),
            str([round(x.end - x.start, 4) for x in o]),
        )
        check(
            f"A12 拆句 span={span} 末句对齐",
            abs(o[-1].end - (1.234 + span)) < 1e-9,
            f"{o[-1].end} vs {1.234 + span}",
        )
    check(
        "A12 拆句不重叠",
        all(
            b.start >= a.start
            for a, b in zip(
                expand_long_segments([Segment(0.0, 3.0, src, tr="整")], c)[0],
                expand_long_segments([Segment(0.0, 3.0, src, tr="整")], c)[0][1:],
            )
        ),
    )

    # 10) 无 on_error 的 App 也要回 JSON 错误,不能掐断连接
    app = webapp.App(
        object(),
        [
            webapp.Route(
                "POST", "/boom", lambda r: (_ for _ in ()).throw(ValueError("坏输入"))
            )
        ],
        ports=range(8831, 8840),
    )
    th = threading.Thread(
        target=lambda: app.serve_forever(),
        daemon=True,  # App.serve_forever 无参数
    )
    th.start()
    try:
        time.sleep(0.4)
        import http.client

        port = app.srv.server_address[1]
        for label, body in (("正常体", b"{}"), ("空体", b"")):
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                conn.request("POST", "/boom", body, {"Content-Length": str(len(body))})
                raw = conn.getresponse().read()
                check(f"A12 路由异常回 JSON {label}", b'"ok": false' in raw, raw[:60])
            except Exception as e:  # noqa: BLE001
                check(
                    f"A12 路由异常回 JSON {label}",
                    False,
                    f"{type(e).__name__} 连接被断",
                )
    finally:
        app.shutdown()

    # 11) 导出时间轴归一化:后句优先,截断不足最小时长则丢弃,ASS/BCC 结果一致
    from jpsub.ass import normalize_timeline, write_ass, write_bcc

    keep, spans, dropped = normalize_timeline([(0.0, 3.0), (1.0, 2.0), (2.5, 4.0)])
    check("A12 归一化保留三条", keep == [0, 1, 2] and dropped == 0, str(spans))
    check(
        "A12 归一化后不重叠",
        all(spans[i][1] <= spans[i + 1][0] for i in range(len(spans) - 1)),
        str(spans),
    )
    check("A12 归一化后句优先", spans[0][1] == 1.0, str(spans[0]))
    # 完全重叠:前面的被挤到 0 长度 -> 丢弃,只留最后一条
    keep2, _spans2, dropped2 = normalize_timeline([(0.0, 5.0), (0.0, 5.0)])
    check("A12 完全重叠只留后句", keep2 == [1] and dropped2 == 1, f"{keep2} {dropped2}")
    # 空/单条
    check("A12 归一化空输入", normalize_timeline([]) == ([], [], 0))
    keep3, spans3, dropped3 = normalize_timeline([(0.0, 3.0)])
    check(
        "A12 归一化单条不变", keep3 == [0] and spans3 == [(0.0, 3.0)] and dropped3 == 0
    )

    # 两个产物时间轴必须一致(否则同一份数据两种导出结果不同)
    ov_segs = [
        Segment(0.0, 3.0, "A", tr="甲"),
        Segment(1.0, 2.0, "B", tr="乙"),
        Segment(2.5, 4.0, "C", tr="丙"),
    ]
    ov_trs = ["甲", "乙", "丙"]
    ap = tmp / "ov.ass"
    bp = tmp / "ov.bcc"
    dr_a = write_ass(ov_segs, ov_trs, ap)
    dr_b = write_bcc(ov_segs, ov_trs, bp)
    ass_spans = []
    for line in ap.read_text(encoding="utf-8").splitlines():
        if line.startswith("Dialogue:"):
            f = line.split(",", 9)
            ass_spans.append((f[1], f[2]))
    bcc_spans = [
        (b["from"], b["to"]) for b in json.loads(bp.read_text(encoding="utf-8"))["body"]
    ]

    def _ass_clock(t: str) -> float:
        h, m, sec = t.split(":")
        return int(h) * 3600 + int(m) * 60 + float(sec)

    check(
        "A12 ASS 与 BCC 时间轴一致",
        len(ass_spans) == len(bcc_spans)
        and all(
            abs(_ass_clock(a[0]) - b[0]) < 2e-3 and abs(_ass_clock(a[1]) - b[1]) < 2e-3
            for a, b in zip(ass_spans, bcc_spans)
        ),
        f"ass={ass_spans} bcc={bcc_spans}",
    )
    check("A12 归一化不丢无重叠字幕", dr_a == 0 and dr_b == 0, f"{dr_a} {dr_b}")

    check(
        "A12 blur 无参数按默认钳制",
        # 无参数 blur 默认强度 20,区域足够大时原样保留
        _clamp_blur({"w": 200, "h": 200, "effect": "blur"}) == "blur:20",
    )

    check(
        "A12 UTF-8 回归",
        len(subtitle.parse(subtitle.decode_bytes(srt.encode("utf-8"))[0]).entries) == 1,
    )


def check_a11_ocr_chain() -> None:
    """A11 OCR→分段→翻译链路:缓存随抽帧几何作废、编号行不混进正文、占位判据锚定整段。"""
    import json as _json

    from jpsub import handoff
    from jpsub.cache import TranslationCache
    from jpsub.ocr import BaiduOcrEngine

    # 1) OCR 缓存:抽帧几何变了必须整批作废(帧名是序号,不含几何信息)
    tmp = Path(harness.scratch(prefix="jpsub_ocr_geo_"))
    try:
        geo_a = {"crop": "0.78:0.02:0.01:0.01", "fps": 2.0, "start": None, "end": None}
        geo_b = {"crop": "1", "fps": 2.0, "start": None, "end": None}
        geo_c = {"crop": "0.78:0.02:0.01:0.01", "fps": 4.0, "start": None, "end": None}
        cp = tmp / "ocr-cache.json"
        pipeline.save_ocr_cache(cp, {"frame_000001.jpg": "A体裁剪的字"}, geo_a)
        check(
            "A11 同几何复用缓存",
            pipeline.load_ocr_cache(cp, False, geo_a)
            == {"frame_000001.jpg": "A体裁剪的字"},
        )
        check("A11 改 crop 后缓存作废", pipeline.load_ocr_cache(cp, False, geo_b) == {})
        check("A11 改 fps 后缓存作废", pipeline.load_ocr_cache(cp, False, geo_c) == {})
        check(
            "A11 不传几何时跳过几何校验",
            pipeline.load_ocr_cache(cp, False) == {"frame_000001.jpg": "A体裁剪的字"},
        )
        check("A11 --force 忽略缓存", pipeline.load_ocr_cache(cp, True, geo_a) == {})
        # 旧版(无 geom 键)缓存在带几何校验时必须作废
        old = tmp / "old.json"
        old.write_text(
            _json.dumps(
                {
                    "frame_000001.jpg": "旧缓存",
                    "__meta__": {
                        "v": 2,
                        "provider": pipeline.settings.OCR_PROVIDER,
                        "language": pipeline.settings.ocr_language(),
                        "upscale": bool(pipeline.settings.OCR_UPSCALE),
                        "model": pipeline.settings.OCR_MODEL,
                    },
                }
            ),
            encoding="utf-8",
        )
        check(
            "A11 无几何的旧缓存在几何校验下作废",
            pipeline.load_ocr_cache(old, False, geo_a) == {},
        )
        # 空 cache 也要落盘:几何变了但这一轮没有帧要识别,只有写出新 __meta__
        # 才能让旧几何的缓存彻底失效
        cp2 = tmp / "empty.json"
        pipeline.save_ocr_cache(cp2, {"frame_000001.jpg": "A体裁剪的字"}, geo_a)
        pipeline.save_ocr_cache(cp2, {}, geo_b)
        check(
            "A11 空缓存落盘使旧几何失效",
            pipeline.load_ocr_cache(cp2, False, geo_a) == {},
            cp2.read_text(encoding="utf-8") if cp2.exists() else "文件未写",
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 2) 位置版 OCR:分隔带编号带尾点/括号时不得混进下一帧正文
    class _FakePos(BaiduOcrEngine):
        _BATCH_ENDPOINTS = (("fake_pos", True),)

        def __init__(self):
            self._exhausted = set()

        def _call(self, endpoint: str, b64: str) -> dict:
            h, sep = 300, self.SEP
            stride = h + sep
            rows = [
                {
                    "words": f"フレーム{f}の文字",
                    "location": {"top": sep + f * stride + 10},
                }
                for f in range(3)
            ]
            rows.append({"words": "1.", "location": {"top": sep + h + 5}})
            rows.append({"words": "(2)", "location": {"top": sep + stride + h + 5}})
            return {"words_result": rows}

    from PIL import Image

    eng = _FakePos()
    canvas = Image.new("RGB", (100, 3 * (300 + BaiduOcrEngine.SEP)))
    frames = eng._run_stitched(canvas, 3, 300, ["a", "b", "c"])
    check(
        "A11 编号带尾点不混进正文",
        frames == ["フレーム0の文字", "フレーム1の文字", "フレーム2の文字"],
        str(frames),
    )

    # 3) 占位判据锚定整段:整段全是 [[..]] 才算占位,句中双方括号是正常译文
    check("A11 整段占位判坏", handoff.is_bad_tr("[[原文一句。]]"))
    check("A11 多块占位判坏", handoff.is_bad_tr("[[一。]][[二。]]"))
    check("A11 [[原句]] 占位判坏", handoff.is_bad_tr(handoff.orig_mark("原文一句。")))
    check(
        "A11 混进本条原文占位判坏",
        handoff.is_bad_tr("译甲[[マジ?]]译乙", "マジ?それってお誘い?"),
    )
    check(
        "A11 别的段落的占位不算本条坏",
        not handoff.is_bad_tr("译甲[[别人一句。]]译乙", "マジ?それってお誘い?"),
    )
    check(
        "A11 模型写的 [[未译]] 也算未译",
        handoff.is_untranslated("[[未译]]"),
    )
    check("A11 空串判坏", handoff.is_bad_tr("") and handoff.is_bad_tr("   "))
    check("A11 句中双方括号不算坏", not handoff.is_bad_tr("他说了[[什么]]"))
    check("A11 译文引号内双方括号不算坏", not handoff.is_bad_tr("「[[重要]]」"))
    check("A11 占位+译文不算坏", not handoff.is_bad_tr("[[一。]]正常译文"))

    # 4) 句中双方括号的译文必须能进缓存、能被长文模式采纳
    tmp2 = Path(harness.scratch(prefix="jpsub_brackets_"))
    try:
        cache = TranslationCache(tmp2 / "c.json")
        real = pipeline.ai.translate_texts_parallel

        def _ok(todo, cfg, **kw):
            d = {k: "他说了[[什么]]" for k, _ in todo}
            if kw.get("on_batch"):
                kw["on_batch"](d)
            return d

        try:
            pipeline.ai.translate_texts_parallel = _ok
            txt = "何か言った。"
            got = pipeline.long_translate([(txt, txt)], {}, quiet=True, cache=cache)
            check(
                "A11 含双方括号的译文不被判废", got[txt] == "他说了[[什么]]", got[txt]
            )
            check("A11 含双方括号的译文进缓存", cache.get(txt) == "他说了[[什么]]")
        finally:
            pipeline.ai.translate_texts_parallel = real
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    def _seg(text: str, tr: str = "") -> object:
        from jpsub import segment

        return segment.Segment(start=0.0, end=1.0, text=text, tr=tr)

    # 4.5) 重翻必须忽略单句缓存(长文模式以前无条件读缓存,--force 形同虚设)
    tmp45 = Path(harness.scratch(prefix="jpsub_force_"))
    try:
        cache45 = TranslationCache(tmp45 / "c.json")
        cache45.put("こんにちは。", "旧译文。")
        cache45.save()
        sent: list[str] = []
        real = pipeline.ai.translate_texts_parallel

        def _fresh(todo, cfg, **kw):
            sent.extend(k for k, _ in todo)
            d = {k: "新译文。" for k, _ in todo}
            if kw.get("on_batch"):
                kw["on_batch"](d)
            return d

        src = "こんにちは。"
        try:
            pipeline.ai.translate_texts_parallel = _fresh
            # 续翻(use_cache=True):命中缓存,不发给 AI
            got = pipeline.long_translate([(src, src)], {}, quiet=True, cache=cache45)
            check("A11 长文续翻命中单句缓存", got[src] == "旧译文。", got[src])
            check("A11 长文续翻不发请求", not sent, str(sent))
            # 重翻(use_cache=False):必须重新翻译,不能拿旧译文凑
            sent.clear()
            got2 = pipeline.long_translate(
                [(src, src)], {}, quiet=True, cache=cache45, use_cache=False
            )
            check("A11 长文重翻重新请求 AI", sent == [src], str(sent))
            check("A11 长文重翻不采用旧译文", got2[src] == "新译文。", got2[src])
        finally:
            pipeline.ai.translate_texts_parallel = real

        # 端到端:pipeline.translate(force=True) 走长文时也不读缓存
        work45 = Path(harness.scratch(prefix="jpsub_force_tr_"))
        try:
            wd45 = pipeline.workdir.WorkDir.at(work45)
            seg_file = wd45.screens
            seg_file.parent.mkdir(parents=True, exist_ok=True)
            handoff.write_segments(
                [_seg(src, tr="旧译文。")],
                seg_file,
            )
            sent.clear()
            try:
                pipeline.ai.translate_texts_parallel = _fresh
                pipeline.translate(
                    pipeline.TranslateRequest(
                        work=work45, force=True, long=True, quiet=True, cfg={}
                    )
                )
            finally:
                pipeline.ai.translate_texts_parallel = real
            segs45 = handoff.read_segments(seg_file)
            joined = "".join(s.tr for s in segs45)
            check(
                "A11 translate --force 长文不沿用旧译文", "旧译文" not in joined, joined
            )
            check("A11 translate --force 长文真的请求了 AI", bool(sent), str(sent))
        finally:
            shutil.rmtree(work45, ignore_errors=True)
    finally:
        shutil.rmtree(tmp45, ignore_errors=True)

    # 5) 端到端:OCR 文本 -> 分段 -> 翻译 -> 展开,每条译文对得上自己的原文
    fd = 0.5
    timed = (
        [(i * fd, "おはよう。") for i in range(4)]
        + [(4 * fd + i * fd, "さようなら。") for i in range(3)]
        + [(7 * fd + i * fd, "またね。") for i in range(3)]
    )
    segs = segment.build_segments(timed, frame_dur=fd)
    table = {"おはよう。": "早上好。", "さようなら。": "再见。", "またね。": "回头见。"}
    tmp3 = Path(harness.scratch(prefix="jpsub_e2e_"))
    try:
        cache3 = TranslationCache(tmp3 / "c.json")
        real = pipeline.ai.translate_texts_parallel

        def _ok2(todo, cfg, **kw):
            d = {k: table[k] for k, _ in todo}
            if kw.get("on_batch"):
                kw["on_batch"](d)
            return d

        try:
            pipeline.ai.translate_texts_parallel = _ok2
            out = pipeline.long_translate(
                [(s.text, s.text) for s in segs], {}, quiet=True, cache=cache3
            )
        finally:
            pipeline.ai.translate_texts_parallel = real
        for s in segs:
            s.tr = out[s.text]
        expanded, _n = pipeline.expand_long_segments(segs, cache3)
        pairs = [(e.text, e.tr) for e in expanded]
        check(
            "A11 每条译文对应自己的原文",
            all(table.get(src) == tr for src, tr in pairs),
            str(pairs),
        )
        check(
            "A11 时间轴连续无重叠",
            all(b.start >= a.end - 1e-6 for a, b in itertools.pairwise(expanded)),
            str([(e.start, e.end) for e in expanded]),
        )
    finally:
        shutil.rmtree(tmp3, ignore_errors=True)


def check_a10_long_split() -> None:
    """A10 长文拆句:碎标点不独立成句、无句末标点的整条不丢译文、未译占位不进缓存。"""
    from jpsub import handoff
    from jpsub.cache import TranslationCache
    from jpsub.segment import Segment

    check(
        "A10 「あ」。 不拆碎标点",
        handoff.split_sents("「あ」。") == ["「あ」。"],
        str(handoff.split_sents("「あ」。")),
    )
    check(
        "A10 『引用』。 不拆碎标点", handoff.split_sents("『引用』。") == ["『引用』。"]
    )
    check(
        "A10 句中残段并入前句",
        handoff.split_sents("「あ」！次。") == ["「あ」", "！次。"],
        str(handoff.split_sents("「あ」！次。")),
    )
    check(
        "A10 续接助词不拆(不回归)",
        handoff.split_sents("「行くぞ」と言った。次だ。")
        == ["「行くぞ」と言った。", "次だ。"],
    )
    check(
        "A10 漏闭引号仍就地拆(不回归)",
        handoff.split_sents("「行くぞ。次だ。") == ["「行くぞ。", "次だ。"],
    )
    # OCR 漏开引号导致的多余闭引号:不能把其后的短词切成独立极短句
    # (实测「...馬鹿」死ね」死刑」...里「死ね」「死刑」被误拆成 2~3 字句)
    orphan = "みんなから馬鹿」死ね」馬鹿乳首」死刑」と言われた。"
    check(
        "A10 多余闭引号不切出极短句",
        all(len(p) > 4 for p in handoff.split_sents(orphan)),
        str(handoff.split_sents(orphan)),
    )
    check("A10 多余闭引号拼接保真", "".join(handoff.split_sents(orphan)) == orphan)
    # 嵌套引号(外层漏闭、内层占用唯一闭引号):内层句末符号必须就地拆,
    # 否则一整段引号内多句合成上百字大段(实测段 11 拆出 118 字句)
    nested = "『それては問題です。この問題で拓也の脳門をヒクつかせる箇所は『代わりが代わリを生んて、また代わりになる。れはおそらく性病を表している。」最後の一節だから止まりません。"
    nested_parts = handoff.split_sents(nested)
    check(
        "A10 嵌套引号内层就地拆(不产大段)",
        max(len(p) for p in nested_parts) < 60,
        str(nested_parts),
    )
    check("A10 嵌套引号拼接保真", "".join(nested_parts) == nested)
    # 合法嵌套引用(全部配对)内层多句必须整段保留,不能被漏闭判据误拆
    legal_nested = (
        "「外側の説明『内側の引用です。もう一句あります。』その後の説明。終わり。」"
    )
    check(
        "A10 合法嵌套整段保留",
        handoff.split_sents(legal_nested) == [legal_nested],
        str(handoff.split_sents(legal_nested)),
    )
    # 合法嵌套 + 串尾别处漏闭:别处的漏闭不能连累前面的合法嵌套
    mixed = "「外『内。句』外。句」「未闭合开头。続き。"
    check(
        "A10 别处漏闭不误拆合法嵌套",
        handoff.split_sents(mixed)[0] == "「外『内。句』外。句」",
        str(handoff.split_sents(mixed)),
    )
    # 拆句后紧邻的有效闭引号不得二次切出「B'」这类伪短句
    closing_after_cut = "「『A。B』C。"
    check(
        "A10 拆句后闭引号不二次切碎片",
        all(
            not p.endswith("』") or len(p) > 4
            for p in handoff.split_sents(closing_after_cut)
        ),
        str(handoff.split_sents(closing_after_cut)),
    )
    # OCR 把「…?」と 认成「…?と」,闭引号落到很远:该引号内整段会自动拆(实测 205 字一句)
    far = "「行くぞ?" + "あ" * 45 + "」次だ。"
    check(
        "A10 引号内句末符号离闭引号过远就地拆",
        handoff.split_sents(far) == ["「行くぞ?", "あ" * 45 + "」", "次だ。"],
        str(handoff.split_sents(far)),
    )
    check(
        "A10 正常闭合引号整句保留(不回归)",
        handoff.split_sents("「大変だったんだぞ!とうしてくれよカス!!」")
        == ["「大変だったんだぞ!とうしてくれよカス!!」"],
        str(handoff.split_sents("「大変だったんだぞ!とうしてくれよカス!!」")),
    )
    check(
        "A10 引号外 !という 不被切断(不回归)",
        handoff.split_sents("奴隷解放!という声が上がった。")
        == ["奴隷解放!", "という声が上がった。"],
        str(handoff.split_sents("奴隷解放!という声が上がった。")),
    )
    # 阈值边界:句末符号与闭引号之间 39 字不拆、40 字拆(钉住 _QUOTE_MISS_GAP)
    near = "「" + "あ" * 10 + "?" + "い" * 39 + "」次だ。"
    over = "「" + "あ" * 10 + "?" + "い" * 40 + "」次だ。"
    check(
        "A10 漏闭引号阈值 39 字不拆",
        len(handoff.split_sents(near)) == 2,
        str(handoff.split_sents(near)),
    )
    check(
        "A10 漏闭引号阈值 40 字拆",
        len(handoff.split_sents(over)) == 3,
        str(handoff.split_sents(over)),
    )
    # 拆出的纯标点段(!、」)原位并入前句,不单独成句送翻
    punct = "「あ?!い" + "う" * 45 + "」次だ。"
    check(
        "A10 碎标点段不独立成句",
        all(
            p.strip() not in ("!", "?", "！", "？", "」", "』")
            for p in handoff.split_sents(punct)
        ),
        str(handoff.split_sents(punct)),
    )
    check(
        "A10 孤立右引号并入前句",
        handoff.split_sents("「あ?と」") == ["「あ?と」"],
        str(handoff.split_sents("「あ?と」")),
    )
    cases = (
        "「あ」。",
        "「あ」！？次。",
        "前。「中」。后。",
        "！！！",
        "「未閉。",
        far,
        "奴隷解放!という声が上がった。",
        "「大変だったんだぞ!とうしてくれよカス!!」",
        near,
        over,
        punct,
        "「あ?と」",
    )
    check(
        "A10 拆句拼接保真",
        all("".join(handoff.split_sents(s)) == s for s in cases),
        str([(s, handoff.split_sents(s)) for s in cases]),
    )

    # 长文模式:拆不出句的原文(无句末标点)翻成后不能被 [[原文]] 吃掉
    orig = pipeline.ai.translate_texts_parallel
    txt = "そんなこと言われても困るんだよなあ"
    try:

        def _ok(todo, cfg, **kw):
            d = {k: "就算你这么说我也很为难啊" for k, _ in todo}
            if kw.get("on_batch"):
                kw["on_batch"](d)
            return d

        pipeline.ai.translate_texts_parallel = _ok
        tmp = Path(harness.scratch(prefix="jpsub_long_"))
        try:
            cache = TranslationCache(tmp / "cache.json")
            got = pipeline.long_translate([(txt, txt)], {}, quiet=True, cache=cache)
            check(
                "A10 无句末标点的整条保留译文",
                got[txt] == "就算你这么说我也很为难啊",
                got[txt],
            )
            expanded, _n = pipeline.expand_long_segments(
                [Segment(0.0, 2.0, txt, tr=got[txt])], cache
            )
            check(
                "A10 单句段不被占位覆盖",
                len(expanded) == 1 and expanded[0].tr == "就算你这么说我也很为难啊",
                str(expanded),
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        # 一句都没译成:整条记 [[原文]],而非留空让"保持整条"分支把原文当译文
        pipeline.ai.translate_texts_parallel = lambda todo, cfg, **kw: {}
        tmp2 = Path(harness.scratch(prefix="jpsub_long_fail_"))
        try:
            got2 = pipeline.long_translate(
                [(txt, txt)], {}, quiet=True, cache=TranslationCache(tmp2 / "c.json")
            )
            check("A10 整条翻译失败记占位", got2[txt] == f"[[{txt}]]", got2[txt])
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)
    finally:
        pipeline.ai.translate_texts_parallel = orig

    # 调整器自动保存:[[未译]]/[[原句]] 占位不得写进缓存
    from jpsub import edit

    tmp = Path(harness.scratch(prefix="jpsub_save_"))
    try:
        hidden = tmp / ".jpsub"
        hidden.mkdir(parents=True)
        handoff.write_segments(
            [Segment(0.0, 3.0, "原文一句。", tr=None)],
            hidden / "screens.json",
        )
        n = edit._save_rows(
            tmp,
            [
                {
                    "start": 0.0,
                    "end": 1.0,
                    "src": "已译句。",
                    "text": "已译好。",
                    "long": True,
                },
                {
                    "start": 1.0,
                    "end": 2.0,
                    "src": "未译句。",
                    "text": handoff.orig_mark("未译句。"),
                    "long": True,
                },
                {
                    "start": 2.0,
                    "end": 3.0,
                    "src": "占位句。",
                    "text": "[[占位句。]]",
                    "long": True,
                },
            ],
            backup=False,
        )
        cache3 = TranslationCache(hidden / "cache.json")
        check("A10 保存写回 3 段", n == 3, str(n))
        check("A10 已译句进缓存", cache3.get("已译句。") == "已译好。")
        check("A10 [[原句]] 占位不进缓存", cache3.get("未译句。") is None)
        check("A10 [[原句]] 占位不进缓存", cache3.get("占位句。") is None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_a7_suite() -> None:
    mods = sorted(p for p in (ROOT / "jpsub").glob("*.py"))
    p = subprocess.run(
        [PY, "-m", "py_compile", *[str(m) for m in mods]],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    check(f"A7 py_compile {len(mods)} 个模块", p.returncode == 0, p.stderr[-400:])
    # 既有验收脚本不受本次重构影响:这里不再嵌套跑它们——整跑由 tests/run_all.py
    # 统一负责,嵌套会让同一脚本被跑好几遍、整跑变慢;改为证明每个脚本都在
    # precommit 映射里,改对应模块时一定会跑。
    for script in (
        "verify_port_tools.py",
        "verify_gui_hardening.py",
        "verify_webapi.py",
        "verify_logs.py",
        "verify_trigger.py",
        "verify_vision.py",
    ):
        check(
            f"A7 {script} 由 precommit 映射驱动",
            (ROOT / "tests" / script).is_file() and bool(harness.triggers(script)),
            "脚本不存在或映射缺失",
        )


def check_a13_prompt() -> None:
    """提示词只有一个来源、位置在程序根、契约与解析器一致。

    这几项钉住三个真实故障:①提示词是程序根目录资源(与 .env/glossary.txt 同类,
    用户可直接编辑),不能被搬进 Python 包去找不到/改不动;②`{punct}` 独占一行,
    非中文目标语时若只替换成空串会留下空行;③模型把行号写成「1，译文」「1-译文」时,
    单句批次曾把行号一起当译文收下。"""
    from jpsub import ai

    check(
        "A13 默认提示词在程序根 prompts/",
        ai.DEFAULT_PROMPT_FILE.is_file(),
        str(ai.DEFAULT_PROMPT_FILE),
    )
    check(
        "A13 提示词目录就是程序根 prompts/",
        ai.DEFAULT_PROMPT_FILE.parent == settings.program_root() / "prompts",
        f"{ai.DEFAULT_PROMPT_FILE.parent} != {settings.program_root() / 'prompts'}",
    )
    check(
        "A13 提示词不放在 Python 包内",
        not (Path(ai.__file__).resolve().parent / "prompts").exists(),
        str(Path(ai.__file__).resolve().parent / "prompts"),
    )
    check(
        "A13 voiceroid 提示词在程序根",
        (ai.DEFAULT_PROMPT_FILE.parent / "voiceroid.txt").is_file(),
    )

    zh = ai.system_prompt()
    for ph in ("{src}", "{tgt}", "{punct}"):
        check(f"A13 占位符 {ph} 已替换", ph not in zh)
    check("A13 契约含输出契约段", "# 输出契约" in zh and "# 硬约束" in zh)
    check("A13 中文目标语带标点规则", "- 标点一律用中文全角" in zh)
    check("A13 中文目标语无连续空行", "\n\n\n" not in zh)

    en = ai.system_prompt(tgt="English")
    check("A13 非中文目标语无标点规则", "标点一律用中文全角" not in en)
    check("A13 非中文目标语无连续空行", "\n\n\n" not in en)
    check("A13 非中文目标语段落完整", "# 输出契约" in en and "# 硬约束" in en)

    for bad in ("jpsub", "jpsub/prompts/不存在.txt"):
        try:
            tpl = ai.system_prompt(prompt_file=bad)
        except FileNotFoundError:
            check(f"A13 缺失文件报错 {bad}", True)
        else:
            check(f"A13 缺失文件报错 {bad}", False, f"返回了 {len(tpl)} 字提示词")

    p = ai._parse_reply_lines
    check(
        "A13 单句全角逗号编号剥离",
        p("1，回家已经很晚了", 1) == ["回家已经很晚了"],
        str(p("1，回家已经很晚了", 1)),
    )
    check(
        "A13 单句连字符编号剥离",
        p("1-回家已经很晚了", 1) == ["回家已经很晚了"],
        str(p("1-回家已经很晚了", 1)),
    )
    check(
        "A13 多句全角逗号编号",
        p("1，一\n2，二", 2) == ["一", "二"],
        str(p("1，一\n2，二", 2)),
    )
    check("A13 编号跳号仍作废", p("1 一\n3 三", 2) is None, str(p("1 一\n3 三", 2)))
    check(
        "A13 单句未译占位原样收下",
        p("1 [[未译]]", 1) == ["[[未译]]"],
        str(p("1 [[未译]]", 1)),
    )
    check(
        "A13 译文自带数字不被误剥",
        p("1 3 年后的故事", 1) == ["3 年后的故事"],
        str(p("1 3 年后的故事", 1)),
    )
    check(
        "A13 单句不以 1 开头时不剥",
        p("2 people showed up", 1) == ["2 people showed up"],
        str(p("2 people showed up", 1)),
    )
    check("A13 小数不当行号", p("1.5 倍速", 1) == ["1.5 倍速"], str(p("1.5 倍速", 1)))

    # 术语预替换:含术语的句子按正常批次发送,重问/补问轮也必须带 ⟦术语⟧
    cfg = {"api_base": "http://x", "api_key": "k", "model": "m"}
    gl = {"ホモ": "木毛", "股間": "股间"}
    orig = ai._chat
    orig_norm = ai._norm_punct
    sent: list[str] = []
    state = {"n": 0}

    def _fake_reline(msgs, _cfg, **_kw):
        state["n"] += 1
        sent.append(msgs[-1]["content"])
        if state["n"] == 1:
            return "没有编号的一行"  # 多句批次 → 解析失败 → 重问轮
        return "1 译文一\n2 译文二"

    ai._chat = _fake_reline
    try:
        ai.translate_texts_parallel(
            [(s, s) for s in ("ホモが股間を叩いた", "精液がすごい")],
            cfg,
            quiet=True,
            concurrency=1,
            group_batch=2,
            glossary=gl,
        )
    finally:
        ai._chat = orig
    check(
        "A13 含术语句子合并成批发送",
        len(sent) == 2 and sent[0].count("\n") == 1 and "⟦木毛⟧" in sent[0],
        sent[0][:80] if sent else "无请求",
    )
    check(
        "A13 重问轮保留术语替换",
        len(sent) > 1 and "⟦木毛⟧" in sent[1] and "⟦股间⟧" in sent[1],
        sent[1][:80] if len(sent) > 1 else "未触发重问",
    )

    sent2: list[str] = []
    state2 = {"n": 0}

    def _fake_refuse(msgs, _cfg, **_kw):
        state2["n"] += 1
        sent2.append(msgs[-1]["content"])
        return "无法翻译" if state2["n"] == 1 else "1 ⟦木毛⟧来了"

    ai._chat = _fake_refuse
    try:
        ai.translate_texts_parallel(
            [("ホモが股間を叩いた", "ホモが股間を叩いた")],
            cfg,
            quiet=True,
            glossary=gl,
        )
    finally:
        ai._chat = orig
    check(
        "A13 补问轮保留术语替换",
        len(sent2) > 1 and "⟦木毛⟧" in sent2[1],
        sent2[1][:80] if len(sent2) > 1 else "未触发补问",
    )

    check("A13 空批次不崩溃", ai.translate_texts_parallel([], cfg, quiet=True) == {})

    seen_sys: dict[str, str] = {}
    ai._chat = lambda msgs, _c, **_kw: (
        seen_sys.setdefault("s", msgs[0]["content"]) and "1|木毛来了"
    )
    try:
        ai.proofread([("ホモが来た", "木毛来了")], cfg, quiet=True, glossary=gl)
    finally:
        ai._chat = orig
    check(
        "A13 校对提示词含术语硬约束",
        "术语硬约束" in seen_sys.get("s", "") and "ホモ→木毛" in seen_sys.get("s", ""),
        seen_sys.get("s", "")[-120:],
    )

    # 内容审查整批被拒:必须落到未译占位。`_flush` 里 censored += 1 曾缺 nonlocal,
    # 走到这条分支就 UnboundLocalError,被线程池吞掉 → 整组句子既无译文也无占位。
    orig_censor = settings.CENSOR_RESET
    ai._chat = lambda msgs, _c, **_kw: (_ for _ in ()).throw(
        ai.CensoredError("content_policy")
    )
    try:
        settings.CENSOR_RESET = True
        out_rej = ai.translate_texts_parallel(
            [("あ", "あ"), ("い", "い")], cfg, quiet=True, concurrency=1, group_batch=1
        )
    finally:
        settings.CENSOR_RESET = orig_censor
        ai._chat = orig
    check(
        "A13 整批被拒不丢句,占位回显原句",
        out_rej == {"あ": "[[あ]]", "い": "[[い]]"},
        str(out_rej),
    )

    # 组内意外异常:该组没写回的句子记未译,不能静默消失
    ai._chat = lambda msgs, _c, **_kw: "1 译文一"
    ai._norm_punct = lambda x: (_ for _ in ()).throw(RuntimeError("boom-in-finish"))
    acc_err: dict[str, str] = {}
    try:
        out_err = ai.translate_texts_parallel(
            [("あ", "あ"), ("い", "い")],
            cfg,
            quiet=True,
            concurrency=1,
            group_batch=2,
            on_batch=acc_err.update,
        )
    finally:
        ai._norm_punct = orig_norm
        ai._chat = orig
    check(
        "A13 组内异常不丢句",
        set(out_err.values()) == {"[[あ]]", "[[い]]"},
        str(out_err),
    )
    # pipeline 靠 on_batch 落盘(返回值会被丢),兜底句也必须经它通知出去
    check("A13 兜底未译通知调用方", acc_err == out_err, str(acc_err))


def check_a14_run_force_retranslates() -> None:
    """run --force(主页「重新OCR翻译」):全部已译也要重翻,不能被 has_pending 跳过。

    save_work 会把同键同原文的旧译文搬回新 segments.json,所以 OCR 结果与上次相同时
    has_pending 为假;只看它会让重跑按钮一次 AI 请求都不发。
    """
    work = _make_work()
    orig = pipeline.translate
    try:
        called: list[bool] = []

        def _fake(req):
            called.append(bool(req.force))
            return work

        pipeline.translate = _fake
        for force, expect in ((True, 1), (False, 0)):
            called.clear()
            pipeline.finish(
                pipeline.RunRequest(
                    extract=pipeline.ExtractRequest(
                        video=work / "golden_case.mp4", work=work, force=force
                    ),
                    translate=pipeline.TranslateRequest(work=work, force=force),
                    batch=True,
                ),
                work,
            )
            tag = "force" if force else "无 force"
            check(
                f"A14 {tag}:全部已译时 translate 调用 {expect} 次",
                len(called) == expect and all(c is force for c in called),
                str(called),
            )
    finally:
        pipeline.translate = orig
        shutil.rmtree(work.parent, ignore_errors=True)

    # 视觉整读识别自带译文:run --force 只重跑识别,不该再让文本 AI 全量重翻
    work = _make_work()
    orig = pipeline.translate
    try:
        called: list[bool] = []

        def _fake(req):
            called.append(bool(req.force))
            return work

        pipeline.translate = _fake
        pipeline.finish(
            pipeline.RunRequest(
                extract=pipeline.ExtractRequest(
                    video=work / "golden_case.mp4", work=work, force=True, vision=True
                ),
                translate=pipeline.TranslateRequest(work=work, force=True),
                batch=True,
            ),
            work,
        )
        check("A14 视觉整读:run --force 不全量重翻", called == [], str(called))
        # 视觉整读漏译的句子仍要兜底翻译,且只补缺句(force=False 走 pending)
        from jpsub import handoff

        seg_file = work / ".jpsub" / "screens.json"
        segs = handoff.read_segments(seg_file)
        # 原文改成缓存里没有的新句、不给译文 → 真待翻(只清 tr 会被缓存回填判成已译)
        segs[0].text = "未译新句"
        segs[0].tr = ""
        handoff.write_segments(segs, seg_file)
        called.clear()
        pipeline.finish(
            pipeline.RunRequest(
                extract=pipeline.ExtractRequest(
                    video=work / "golden_case.mp4", work=work, force=True, vision=True
                ),
                translate=pipeline.TranslateRequest(work=work, force=True),
                batch=True,
            ),
            work,
        )
        check("A14 视觉整读:缺译句仍兜底且不全量重翻", called == [False], str(called))
    finally:
        pipeline.translate = orig
        shutil.rmtree(work.parent, ignore_errors=True)

    # extract --force 只重跑 OCR(archive/cli.md),已译句子沿用;run --force 才整片重翻
    from jpsub import cli

    for argv, expect in (
        (["run", "v.mp4", "--force"], True),
        (["extract", "v.mp4", "--force"], False),
    ):
        req = cli._run_request(cli.parse_args(argv))
        check(
            f"A14 {argv[0]} --force 重翻={expect}",
            req.translate is not None and req.translate.force is expect,
            str(req.translate and req.translate.force),
        )


def check_a15_ocr_progress() -> None:
    """ocr_dedup 的 progress 回调:逐帧上报,总数按去重后帧数(主页任务板进度用)。"""
    tmp = Path(harness.scratch(prefix="jpsub_ocrprog_"))
    try:
        p1, p2, p3 = (tmp / f"{i}.jpg" for i in (1, 2, 3))
        from PIL import Image

        Image.new("RGB", (16, 16), "white").save(p1)
        p2.write_bytes(p1.read_bytes())  # 同字节 → 掩膜撞车时用对比指纹也判为同帧
        Image.new("RGB", (16, 16), "black").save(p3)

        class _E:
            calls = 0

            def run(self, path: Path) -> str:
                _E.calls += 1
                return path.stem

        seen: list[tuple[int, int]] = []
        # 前两帧同掩膜 → 去重后只识别 2 帧,进度总数应为 2 而不是 3
        out = pipeline.ocr_dedup(
            _E(),
            [(b"m1", p1), (b"m1", p2), (b"m2", p3)],
            progress=lambda i, n: seen.append((i, n)),
        )
        check("A15 进度总数按去重后帧数", seen == [(1, 2), (2, 2)], str(seen))
        check("A15 进度不影响识别结果", out == ["1", "1", "3"], str(out))
        check("A15 去重后只识别唯一帧", _E.calls == 2, str(_E.calls))

        # 真实 extract 路径:ExtractRequest.progress 要一路传到 ocr_dedup
        seen2: list[tuple[int, int]] = []
        pipeline.extract(
            pipeline.ExtractRequest(
                video=_tiny_video(tmp),
                work=tmp / "clip_sm77777",
                fps=2,
                crop="0.25",
                engine=_E(),
                force=True,
                quiet=True,
                progress=lambda i, n: seen2.append((i, n)),
            )
        )
        check(
            "A15 extract 把 OCR 进度传给调用方",
            bool(seen2) and seen2[-1][0] == seen2[-1][1],
            str(seen2[:3]),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_a16_inline_run_open_editor() -> None:
    """网页内联任务不能同步打开译文调整器:editor() 阻塞到关窗,会把主页唯一的
    任务线程锁死,之后点的任务全部停在排队(连点两个工作目录最明显)。"""
    from jpsub import edit as edit_mod

    work = _make_work()
    calls: list[Path] = []
    orig = edit_mod.editor
    edit_mod.editor = lambda w: calls.append(Path(w))
    try:
        base = {
            "extract": pipeline.ExtractRequest(
                video=work / "golden_case.mp4", work=work
            ),
            "translate": pipeline.TranslateRequest(
                work=work
            ),  # golden 全部已译,不发起翻译
        }
        # golden 已全译:打桩守卫,翻译一旦真出网立刻失败
        orig_ai = pipeline.ai.translate_texts_parallel

        def _no_ai(*a, **k):
            raise AssertionError("golden 应全已译:会真发 AI 请求")

        pipeline.ai.translate_texts_parallel = _no_ai
        try:
            pipeline.finish(pipeline.RunRequest(open_editor=False, **base), work)
            check("A16 网页任务不打开调整器", calls == [], str(calls))
            pipeline.finish(pipeline.RunRequest(open_editor=True, **base), work)
            check("A16 CLI 任务仍打开调整器", calls == [work], str(calls))
        finally:
            pipeline.ai.translate_texts_parallel = orig_ai
    finally:
        edit_mod.editor = orig
        shutil.rmtree(work.parent, ignore_errors=True)


def check_a17_long_explicit_off() -> None:
    """长文模式三态:显式 long=False(取消勾选「长文」/--no-long)必须压过
    settings.TAG_LONG 的标签自动启用;只有 long=None(未指定)才按标签启用。"""
    from jpsub import handoff, segment

    tmp = Path(harness.scratch(prefix="jpsub_pipeline_taglong_"))
    work = tmp / "tag_long_sm1"
    (work / ".jpsub").mkdir(parents=True)
    (work / "info.txt").write_text("标签:例のアレ, 人力拓也\n", encoding="utf-8")
    seg_file = work / ".jpsub" / "screens.json"
    handoff.write_segments(
        [segment.Segment(start=0.0, end=1.0, text="おはよう。こんにちは。", tr="")],
        seg_file,
    )
    orig_long = pipeline.long_translate
    orig_par = pipeline.ai.translate_texts_parallel
    orig_tag = settings.TAG_LONG
    seen: list[str] = []

    def _fake_long(items, cfg, **kw):
        seen.append("long")
        for k, _ in items:
            if kw.get("on_item"):
                kw["on_item"](k, "早上好。你好。")
        return {}

    def _fake_plain(todo, cfg, **kw):
        seen.append("plain")
        return {k: "译文" for k, _ in todo}

    settings.TAG_LONG = {"拓也"}  # 标签命中「人力拓也」
    pipeline.long_translate = _fake_long
    pipeline.ai.translate_texts_parallel = _fake_plain
    cfg = {"api_base": "http://127.0.0.1:1", "api_key": "k", "model": "m"}
    try:
        pipeline.translate(
            pipeline.TranslateRequest(
                work=work, long=False, force=True, quiet=True, cfg=cfg
            )
        )
        check(
            "A17 显式长文=False 时标签不启用拆句",
            seen == ["plain"],
            str(seen),
        )
        seen.clear()
        pipeline.translate(
            pipeline.TranslateRequest(work=work, force=True, quiet=True, cfg=cfg)
        )
        check(
            "A17 未指定长文时按 TAG_LONG 标签启用拆句",
            seen == ["long"],
            str(seen),
        )
    finally:
        settings.TAG_LONG = orig_tag
        pipeline.long_translate = orig_long
        pipeline.ai.translate_texts_parallel = orig_par
        shutil.rmtree(tmp, ignore_errors=True)


def check_a19_long_paths_by_workflow() -> None:
    """读图/OCR × long 开关的四种产物路径:长文收尾只展开 OCR 屏(带 text),
    视觉整读屏直接用 screens.json 的子项;run/extract 走 finish 时显式 --no-long
    也会把长文产物塌回整条(与 translate 子命令一致)。"""
    from jpsub import handoff, segment

    tmp = Path(harness.scratch(prefix="jpsub_pipeline_longpaths_"))
    work = tmp / "longpaths_sm1"
    (work / ".jpsub").mkdir(parents=True)
    seg_file = work / ".jpsub" / "screens.json"
    src = "第一句。第二句。"
    orig_par = pipeline.ai.translate_texts_parallel
    orig_tag = settings.TAG_LONG
    settings.TAG_LONG = set()
    cfg = {"api_base": "http://127.0.0.1:1", "api_key": "k", "model": "m"}

    def _fake(todo, cfg, **kw):
        d = {k: "T:" + k for k, _ in todo}
        if kw.get("on_batch"):
            kw["on_batch"](d)
        return d

    pipeline.ai.translate_texts_parallel = _fake
    try:
        # 读图 + 长文:视觉整读屏(无 text)的子项不被本地拆句,译文合并回原条目
        handoff.write_screens(
            [handoff.Screen(0.0, 5.0, [segment.Segment(0.0, 5.0, src, tr=None)])],
            seg_file,
        )
        pipeline.translate(
            pipeline.TranslateRequest(work=work, long=True, quiet=True, cfg=cfg)
        )
        after = handoff.read_screens(seg_file)
        check(
            "A19 读图+长文:视觉整读屏子项不本地拆句",
            len(after) == 1
            and after[0].text is None
            and [g.text for g in after[0].segments] == [src]
            and after[0].segments[0].tr == "T:第一句。T:第二句。",
            str([(sc.text, [(g.text, g.tr) for g in sc.segments]) for sc in after]),
        )
        # 缓存里恰有单句键时也不拆(否则会被旧单句译文覆盖改写屏结构)
        from jpsub.cache import TranslationCache

        cache = TranslationCache(pipeline.workdir.WorkDir.at(work).cache)
        cache.put("第一句。", "S1")
        cache.put("第二句。", "S2")
        cache.save()
        handoff.write_screens(
            [handoff.Screen(0.0, 5.0, [segment.Segment(0.0, 5.0, src, tr="整条。")])],
            seg_file,
        )
        pipeline.translate(
            pipeline.TranslateRequest(work=work, long=True, quiet=True, cfg=cfg)
        )
        after = handoff.read_screens(seg_file)
        check(
            "A19 读图+长文:有单句缓存键也不改写视觉整读屏",
            len(after[0].segments) == 1 and after[0].segments[0].tr == "整条。",
            str([(g.text, g.tr) for g in after[0].segments]),
        )
        # OCR + 长文:带整屏 text 的屏照常展开成单句段
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0, 5.0, [segment.Segment(0.0, 5.0, src, tr=None)], text=src
                )
            ],
            seg_file,
        )
        pipeline.translate(
            pipeline.TranslateRequest(work=work, long=True, quiet=True, cfg=cfg)
        )
        after = handoff.read_screens(seg_file)
        check(
            "A19 OCR+长文:带 text 屏照常展开单句段",
            [g.text for g in after[0].segments] == ["第一句。", "第二句。"]
            and [g.tr for g in after[0].segments] == ["S1", "S2"],
            str([(g.text, g.tr) for g in after[0].segments]),
        )
        # OCR 长文产物 + 显式 --no-long 走 finish(run/extract 路径):塌回整条
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    5.0,
                    [
                        segment.Segment(0.0, 2.5, "第一句。", tr="S1"),
                        segment.Segment(2.5, 5.0, "第二句。", tr="S2"),
                    ],
                    text=src,
                )
            ],
            seg_file,
        )
        pipeline.finish(
            pipeline.RunRequest(
                extract=pipeline.ExtractRequest(
                    video=tmp / "v.mp4", work=work, quiet=True
                ),
                translate=pipeline.TranslateRequest(
                    work=work, video=tmp / "v.mp4", long=False, quiet=True, cfg=cfg
                ),
                open_editor=False,
            ),
            work,
        )
        after = handoff.read_screens(seg_file)
        check(
            "A19 OCR+关长文走 finish:已译长文产物塌回整条",
            len(after) == 1
            and [g.text for g in after[0].segments] == [src]
            and after[0].text == src,
            str([(sc.text, [(g.text, g.tr) for g in sc.segments]) for sc in after]),
        )
        # 视觉整读屏 + 关长文走 finish:屏结构不动
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    5.0,
                    [
                        segment.Segment(0.0, 2.5, "第一句。", tr="S1"),
                        segment.Segment(2.5, 5.0, "第二句。", tr="S2"),
                    ],
                )
            ],
            seg_file,
        )
        pipeline.finish(
            pipeline.RunRequest(
                extract=pipeline.ExtractRequest(
                    video=tmp / "v.mp4", work=work, quiet=True
                ),
                translate=pipeline.TranslateRequest(
                    work=work, video=tmp / "v.mp4", long=False, quiet=True, cfg=cfg
                ),
                open_editor=False,
            ),
            work,
        )
        after = handoff.read_screens(seg_file)
        check(
            "A19 读图+关长文走 finish:屏结构不动",
            [g.text for g in after[0].segments] == ["第一句。", "第二句。"]
            and after[0].text is None,
            str([(sc.text, [g.text for g in sc.segments]) for sc in after]),
        )
    finally:
        pipeline.ai.translate_texts_parallel = orig_par
        settings.TAG_LONG = orig_tag
        shutil.rmtree(tmp, ignore_errors=True)


def check_a18_long_off_uses_whole_screen_text() -> None:
    """关掉长文(long=False)就与长文无关:上次展开出的单句子项不能拿来翻译,
    带整屏原文(text)的屏换回整条送翻;视觉整读屏(无 text)保持模型拆好的单句。"""
    from jpsub import handoff, segment

    tmp = Path(harness.scratch(prefix="jpsub_pipeline_longoff_"))
    work = tmp / "longoff_sm1"
    (work / ".jpsub").mkdir(parents=True)
    (work / "info.txt").write_text("标签:無関係\n", encoding="utf-8")
    seg_file = work / ".jpsub" / "screens.json"
    src = "おはよう。こんにちは。"
    # 当前状态:上次长文展开后的单句子项(带译文),屏上留着整屏原文 text
    handoff.write_screens(
        [
            handoff.Screen(
                0.0,
                2.0,
                [
                    segment.Segment(0.0, 1.0, "おはよう。", tr="早上好。"),
                    segment.Segment(1.0, 2.0, "こんにちは。", tr="你好。"),
                ],
                text=src,
            )
        ],
        seg_file,
    )
    sent: list[list[str]] = []
    real = pipeline.ai.translate_texts_parallel
    orig_tag = settings.TAG_LONG
    settings.TAG_LONG = set()
    cfg = {"api_base": "http://127.0.0.1:1", "api_key": "k", "model": "m"}

    def _fake(todo, cfg, **kw):
        sent.append([k for k, _ in todo])
        d = {k: "译文。" for k, _ in todo}
        if kw.get("on_batch"):
            kw["on_batch"](d)
        return d

    pipeline.ai.translate_texts_parallel = _fake
    try:
        pipeline.translate(
            pipeline.TranslateRequest(
                work=work, long=False, force=True, quiet=True, cfg=cfg
            )
        )
        check("A18 关掉长文后按整屏原文送翻", sent == [[src]], str(sent))
        after = handoff.read_screens(seg_file)
        flat = handoff.flatten(after)
        check(
            "A18 关掉长文后段落回到整条原文",
            [s.text for s in flat] == [src] and flat[0].tr == "译文。",
            str([(s.text, s.tr) for s in flat]),
        )
        check(
            "A18 关掉长文后屏仍是整屏结构(text 保留、未拆句)",
            len(after) == 1 and after[0].text == src and not handoff.is_split(after),
            str([(sc.text, len(sc.segments)) for sc in after]),
        )
        check(
            "A18 换段落结构前备份了 screens.json",
            bool(pipeline.workdir.WorkDir.at(work).backup_names("screens.json")),
        )
        # 视觉整读屏没有整屏原文(text=None):模型拆好的单句不动,照常送去翻
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    2.0,
                    [
                        segment.Segment(0.0, 1.0, "おはよう。", tr=""),
                        segment.Segment(1.0, 2.0, "こんにちは。", tr=""),
                    ],
                )
            ],
            seg_file,
        )
        sent.clear()
        pipeline.translate(
            pipeline.TranslateRequest(
                work=work, long=False, force=True, quiet=True, cfg=cfg
            )
        )
        check(
            "A18 视觉整读屏无 text 时保持单句照常翻",
            sent == [["おはよう。", "こんにちは。"]],
            str(sent),
        )
        check(
            "A18 视觉整读屏子项未被换回整条",
            [s.text for s in handoff.read_segments(seg_file)]
            == ["おはよう。", "こんにちは。"],
            str([s.text for s in handoff.read_segments(seg_file)]),
        )
    finally:
        settings.TAG_LONG = orig_tag
        pipeline.ai.translate_texts_parallel = real
        shutil.rmtree(tmp, ignore_errors=True)


def check_a19_selected_only_crop1_filter() -> None:
    """--selected-only + crop 1 低字数帧过滤:纯标题/空帧跳过,
    段内有够字帧则重选 key 保正文;crop 1 判定只认 CROP_PRESETS["1"],底部不命中。"""
    from PIL import Image

    def mask(size: tuple[int, int], n: int) -> Image.Image:
        im = Image.new("L", size, 0)
        w = size[0]
        for i in range(n):
            im.putpixel((i % w, i // w), 255)
        return im

    # 真实掩膜固定 256×64(面积16384),阈值=800px:用 900 作"够字"、10 作"低字"
    size = (256, 64)
    spans = [
        (0, 2, 2),  # key 够字(900),保留
        (3, 5, 4),  # key 低字(10),但段内帧5有 900 -> 重选 key=5
        (6, 8, 7),  # key 低字(15),段内全低 -> 整段跳过
    ]
    masks = [mask(size, n) for n in (700, 800, 900, 10, 15, 900, 5, 15, 6)]
    out = pipeline.filter_low_text_spans(spans, masks)
    check("a19 够字段保留", out[0] == (0, 2, 2), str(out))
    check("a19 段内有正文重选key", out[1] == (3, 5, 5), str(out))
    check("a19 纯低字段跳过", len(out) == 2, str(out))

    # 基准比例×基准面积 = 原绝对阈值 800(证明归一化等价)
    from jpsub import frames as _frames

    base_area = _frames.DIFF_SIZE[0] * _frames.DIFF_SIZE[1]
    check("a19 归一化等价800px", abs(pipeline.LOW_TEXT_RATIO * base_area - 800) < 1e-9)

    # 防御性:阈值随掩膜面积缩放(真实掩膜尺寸固定,此处验证函数不硬编码 800)。
    # 面积×4(512×128)时阈值×4=3200,同样 900px 从够字变低字
    small = pipeline.filter_low_text_spans([(0, 0, 0)], [mask((256, 64), 900)])
    big = pipeline.filter_low_text_spans([(0, 0, 0)], [mask((512, 128), 900)])
    check("a19 基准掩膜900px够字保留", len(small) == 1, str(small))
    check("a19 大面积掩膜900px低字跳过", len(big) == 0, str(big))
    check(
        "a19 空masks不crash",
        pipeline.filter_low_text_spans([(0, 0, 0)], []) == [(0, 0, 0)],
    )

    # crop 1 判定:只认预设 1 的值,底部 crop / 任意值不命中
    full = (settings.CROP_PRESETS or {}).get("1")
    check("a19 crop1命中", pipeline.is_full_frame_crop(full) is True, str(full))
    check(
        "a19 底部crop不命中",
        pipeline.is_full_frame_crop("0.78:0.02:0.01:0.01") is False,
    )
    check("a19 无预设1时安全", pipeline.is_full_frame_crop("whatever") is False)


def check_a20_translate_cache_backfill_saved() -> None:
    """段上缺 tr 但翻译缓存里全有:回填后即使没有待翻句也要写回 screens.json。"""
    from jpsub import handoff, segment
    from jpsub.cache import TranslationCache

    tmp = Path(harness.scratch(prefix="jpsub_pipeline_backfill_"))
    work = tmp / "backfill_sm1"
    hidden = work / ".jpsub"
    hidden.mkdir(parents=True)
    seg_file = hidden / "screens.json"
    handoff.write_screens(
        [
            handoff.Screen(
                0.0,
                2.0,
                [
                    segment.Segment(0.0, 1.0, "あ"),
                    segment.Segment(1.0, 2.0, "い"),
                ],
                text=None,
            )
        ],
        seg_file,
    )
    c = TranslationCache(hidden / "cache.json")
    c.put("あ", "啊")
    c.put("い", "咦")
    c.save()
    orig = pipeline.ai.translate_texts_parallel

    def boom(*a, **k):
        raise AssertionError("缓存命中时不该发请求")

    pipeline.ai.translate_texts_parallel = boom
    try:
        pipeline.translate(pipeline.TranslateRequest(work=work, quiet=True))
        flat = handoff.flatten(handoff.read_screens(seg_file))
        check(
            "A20 无待翻句时缓存回填译文仍落盘",
            [s.tr for s in flat] == ["啊", "咦"],
            str([s.tr for s in flat]),
        )
    finally:
        pipeline.ai.translate_texts_parallel = orig
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for fn in (
        check_a1_interface,
        check_a2_callers,
        check_a3_a4_golden,
        check_a5_commands,
        check_a6_skip_force,
        check_a8_translate_without_work,
        check_a9_ocr_failure_keeps_segments,
        check_a10_long_split,
        check_a11_ocr_chain,
        check_a12_robustness,
        check_a13_prompt,
        check_a14_run_force_retranslates,
        check_a15_ocr_progress,
        check_a16_inline_run_open_editor,
        check_a17_long_explicit_off,
        check_a18_long_off_uses_whole_screen_text,
        check_a19_long_paths_by_workflow,
        check_a19_selected_only_crop1_filter,
        check_a20_translate_cache_backfill_saved,
        check_a7_suite,
    ):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(f"{fn.__name__} 未抛异常", False, f"{type(e).__name__}: {e}")
    print(f"\n通过 {_passed} 项,失败 {_failed} 项")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
