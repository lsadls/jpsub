"""验收脚本:自动去人 `jpsub mask --auto`(change: improve-auto-deman)。

用法: ``.venv/bin/python tests/verify_deman.py``
覆盖 brief A1-A11 与 spec 场景 A12-A18,逐项打印结果;全部通过时退出码 0。

测试片是固化的 fixture ``tests/fixtures/media/deman.mp4``:320x240 / 10fps /
8 秒,第 3–6 秒有一个 80x80 肤色块(左上 120,80),其余时段无肤色。
不扫 output/ 的真实条目:随本地数据变动,还要解码十几部全长视频。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

FIXTURE = ROOT / "tests" / "fixtures" / "media" / "deman.mp4"
W, H = 320, 240
TRUTH = {"start": 3.0, "end": 6.0, "x": 120, "y": 80, "w": 80, "h": 80}
POS_TIMES = (3.5, 4.5, 5.5)  # 肤色块出现时段
NEG_TIMES = (0.5, 7.0)  # 无肤色时段
RECALL_MIN = 0.35  # A2/A13
HALF_MIN = 0.15  # A3/A13
ENTRY_MAX = 0.60  # A4/A9/A15

results: list[tuple[str, str, bool, str]] = []


def check(ids: str, name: str, ok: bool, detail: str = "") -> None:
    results.append((ids, name, bool(ok), detail))


def run_cli(*args: str) -> subprocess.CompletedProcess:
    code = "import sys; from jpsub.cli import main; main(sys.argv[1:])"
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def frame_rgb(path: Path, t: float):
    import numpy as np

    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(t),
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(out, dtype=np.uint8)[: W * H * 3].reshape(H, W, 3)


def probe(path: Path, entries: str) -> str:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            entries,
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout.strip()


def overlap(a, b) -> int:
    return max(0, min(a.x + a.w, b[0] + b[2]) - max(a.x, b[0])) * max(
        0, min(a.y + a.h, b[1] + b[3]) - max(a.y, b[1])
    )


def covering(entries, t):
    return [e for e in entries if e.start <= t < e.end]


def make_work(tmp: Path) -> tuple[Path, Path]:
    """铺一个 output/<条目>/ 工作目录:固化测试片 + 手工基线 masks.json。"""
    from jpsub import workdir

    work = tmp / "output" / "条目A"
    (work / ".jpsub").mkdir(parents=True)
    video = work / "条目A.mp4"
    shutil.copyfile(FIXTURE, video)
    manual = workdir.WorkDir.of(video).masks
    manual.write_text(
        json.dumps([dict(TRUTH, effect="color:000000", vol=1.0)], ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    return video, manual


def main() -> int:
    if not FIXTURE.is_file():
        print(f"错误:缺测试片 {FIXTURE}")
        return 2
    try:
        import numpy  # noqa: F401
    except ImportError:
        print("[skip] 没装可选依赖 numpy,跳过自动去人验收(AGENTS:不算回归)")
        return 0
    missing = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if missing:  # 宿主缺多媒体工具:跳过而不是崩溃
        print(f"[skip] 缺 {', '.join(missing)},跳过自动去人验收")
        return 0

    from jpsub.deman import auto_masks_path
    from jpsub.frames import video_duration
    from jpsub.masks import parse_masks

    tmp = Path(harness.scratch(prefix="deman-verify-"))
    try:
        video, manual_path = make_work(tmp)
        before = hashlib.sha256(manual_path.read_bytes()).hexdigest()
        manual = parse_masks(manual_path)
        fa = W * H

        proc = run_cli("mask", "--auto", str(video))
        check("A1", "mask --auto 退出码 0", proc.returncode == 0, proc.stderr[-200:])
        auto_path = auto_masks_path(video)
        auto = parse_masks(auto_path) if auto_path.exists() else []
        parse_ok = bool(auto) and all(
            e.start < e.end and e.w > 0 and e.h > 0 and e.effect for e in auto
        )
        check("A1", "产出可解析、条目合法的 auto 文件", parse_ok, str(auto_path))
        check("A6", "自动结果与手工清单分文件存放", auto_path != manual_path)

        max_entry = max((e.w * e.h / fa for e in auto), default=0.0)
        hit = half = 0
        for t in POS_TIMES:
            cov = covering(auto, t)
            boxes = [m for m in manual if m.start <= t < m.end]
            if any(overlap(e, (b.x, b.y, b.w, b.h)) > 0 for e in cov for b in boxes):
                hit += 1
                best = max(
                    min(
                        1.0,
                        sum(overlap(e, (b.x, b.y, b.w, b.h)) for e in cov)
                        / (b.w * b.h),
                    )
                    for b in boxes
                )
                if best >= 0.5:
                    half += 1
        recall = hit / len(POS_TIMES)
        half_ratio = half / len(POS_TIMES)
        check(
            "A2/A13",
            f"基线时段相交召回 {recall:.0%} >= {RECALL_MIN:.0%}",
            recall >= RECALL_MIN,
            f"{hit}/{len(POS_TIMES)}",
        )
        check(
            "A3/A13",
            f"≥50% 面积命中 {half_ratio:.0%} >= {HALF_MIN:.0%}",
            half_ratio >= HALF_MIN,
            f"{half}/{len(POS_TIMES)}",
        )
        check(
            "A4/A9/A15",
            f"单条最大面积 {max_entry:.0%} < {ENTRY_MAX:.0%}",
            max_entry < ENTRY_MAX,
        )
        check(
            "A5/A16",
            "手工 masks.json 未被修改",
            hashlib.sha256(manual_path.read_bytes()).hexdigest() == before,
        )

        for t in POS_TIMES:
            cov = covering(auto, t)
            boxes = [m for m in manual if m.start <= t < m.end]
            got = any(overlap(e, (b.x, b.y, b.w, b.h)) > 0 for e in cov for b in boxes)
            check(
                "A7/A12",
                f"{t}s 有覆盖且与基线框相交",
                bool(cov) and got,
                f"覆盖={len(cov)} 基线框={len(boxes)}",
            )

        for t in NEG_TIMES:
            area = sum(e.w * e.h for e in covering(auto, t))
            check(
                "A8/A14",
                f"{t}s 覆盖 < 整帧 5%",
                area < 0.05 * fa,
                f"占比={area / fa:.1%}",
            )

        ones = [e for e in auto if abs((e.end - e.start) - 1.0) < 1e-6]
        check(
            "A17",
            "连续命中已合并为区间条目",
            bool(auto) and len(ones) < len(auto),
            f"总条目={len(auto)} 单秒条目={len(ones)}",
        )

        # A10/A11/A18:maskapply 后基线框内纯黑,时长/帧率一致
        masked = Path(str(video) + ".auto.masked.mp4")
        proc = run_cli("maskapply", str(video), str(auto_path), "-o", str(masked))
        check(
            "A18",
            "jpsub maskapply 正常退出且产出 .masked.mp4",
            proc.returncode == 0 and masked.exists(),
            proc.stderr[-200:],
        )
        if masked.exists():
            for t in POS_TIMES:
                img = frame_rgb(masked, t)
                boxes = [m for m in manual if m.start <= t < m.end]
                total = black = 0
                for b in boxes:
                    sub = img[b.y : b.y + b.h, b.x : b.x + b.w]
                    total += sub.shape[0] * sub.shape[1]
                    black += int((sub.max(axis=2) <= 8).sum())
                ratio = black / total if total else 0.0
                check(
                    "A10/A18",
                    f"{t}s 基线框内 ≥80% 为纯黑",
                    ratio >= 0.8,
                    f"纯黑={ratio:.1%}",
                )
            dur_src, dur_out = video_duration(video), video_duration(masked)
            fps_src, fps_out = (
                probe(video, "stream=r_frame_rate"),
                probe(masked, "stream=r_frame_rate"),
            )
            check(
                "A11/A18",
                "输出时长与原片一致(±0.5s)",
                abs(dur_out - dur_src) <= 0.5,
                f"{dur_src:.2f}s -> {dur_out:.2f}s",
            )
            check(
                "A11/A18",
                "输出帧率与原片一致",
                fps_src == fps_out,
                f"{fps_src} -> {fps_out}",
            )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed = [r for r in results if not r[2]]
    for ids, name, ok, detail in results:
        print(
            f"[{'PASS' if ok else 'FAIL'}] {ids} {name}"
            + (f" — {detail}" if detail else "")
        )
    print(
        f"\n合计 {len(results)} 项,通过 {len(results) - len(failed)},失败 {len(failed)}"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
