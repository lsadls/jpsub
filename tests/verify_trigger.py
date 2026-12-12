"""验收:关键帧筛选的换段/合并判据(trigger.select_keyframes)。

钉住三个真实故障(某视频 1:09 起整屏 33 秒漏识别):
- 掩膜太糊时,不同句子在掩膜上的交叠率逼近判据门槛 → 换屏被判"同页续写";
- 换段判定用写死的绝对像素门槛(800px),全画面裁剪时文字只占 1~3% 面积,
  门槛永不满足 → 换段检测失效;
- 事后合并的交叠门槛过低,把不同句子并成一页,关键帧落到下一句上。

用合成掩膜直接驱动判据(不依赖视频/OCR),覆盖:换屏切开、同屏合并、
稀疏文字(约 1% 面积)仍能切开、关键帧取段内静止末帧。

运行:``.venv/bin/python tests/verify_trigger.py``;全部通过时退出码 0。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jpsub import trigger
from jpsub.frames import _DIFF_SIZE

_passed = 0
_failed = 0
SIZE = _DIFF_SIZE  # 合成掩膜与真实掩膜同尺寸,判据里的面积比例才等价


def check(name: str, cond: bool, detail: str = "") -> None:
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"[ok  ] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}{(' ' + detail) if detail else ''}")


def _mask(strokes: list[tuple[int, int, int]]) -> Image.Image:
    """按 (行号, 起始 x, 笔画数) 画白色笔画掩膜:模拟底部若干行字幕。"""
    im = Image.new("L", SIZE, 0)
    d = ImageDraw.Draw(im)
    for row, x0, n in strokes:
        y = SIZE[1] - 10 - row * 8
        for k in range(n):
            x = x0 + k * 6
            d.rectangle((x, y, x + 4, y + 3), fill=255)
    return im


def _px(im: Image.Image) -> int:
    return im.convert("L").point(lambda p: 255 if p else 0).histogram()[255]


def _run(masks: list[Image.Image], cores: list[Image.Image], th: float = 2.0):
    diffs = trigger.mask_diffs(masks)
    return trigger.select_keyframes(
        diffs,
        change_threshold=th,
        settle_frames=2,
        max_run=10,
        merge_short_pauses=True,
        masks=masks,
        cores=cores,
    )


def main() -> int:
    # A 屏:3 行不同笔画;B 屏:2 行不同位置(换屏)
    a = _mask([(0, 10, 18), (1, 20, 14), (2, 30, 10)])
    b = _mask([(0, 60, 12), (1, 90, 20)])
    pa, _pb = _px(a), _px(b)
    total = SIZE[0] * SIZE[1]
    check("合成掩膜文字占比 3%~8%", 0.03 <= pa / total <= 0.08, f"{pa}/{total}")
    check(
        "不同句子的交叠率 < 0.7",
        trigger._overlap_ratio(a, b) < 0.7,
        f"{trigger._overlap_ratio(a, b):.3f}",
    )

    seq_a = [a] * 3 + [b] * 5
    spans = _run(seq_a, seq_a)
    check("换屏被切成 2 段", len(spans) == 2, str(spans))
    check(
        "关键帧分别落在各自屏的静止末帧",
        spans == [(0, 2, 2), (3, 7, 7)],
        str(spans),
    )

    # 稀疏文字:只占约 1.2% 面积(旧写死 800px 门槛下换段检测永不触发)
    small_a = _mask([(0, 10, 6), (1, 40, 6)])
    small_b = _mask([(0, 120, 6), (1, 150, 6)])
    psa = _px(small_a)
    check("稀疏掩膜文字占比 ~1%", 0.008 <= psa / total <= 0.02, f"{psa}/{total}")
    check(
        "稀疏掩膜换段判定可触发(比例门槛)",
        psa >= trigger._MIN_TEXT_RATIO * total,
        f"{psa} vs {trigger._MIN_TEXT_RATIO * total}",
    )
    spans2 = _run([small_a] * 2 + [small_b] * 4, [small_a] * 2 + [small_b] * 4)
    check("稀疏文字换屏仍切成 2 段", len(spans2) == 2, str(spans2))

    # 同屏:同一屏的抖动(位移 1px)应合并成 1 段
    jitter = _mask([(0, 11, 18), (1, 21, 14), (2, 31, 10)])
    check(
        "同屏抖动交叠率 >= 0.7",
        trigger._overlap_ratio(a, jitter) >= 0.7,
        f"{trigger._overlap_ratio(a, jitter):.3f}",
    )
    spans3 = _run([a, jitter] * 3, [a, jitter] * 3)
    check("同屏抖动不切段", len(spans3) == 1, str(spans3))

    print(f"\n通过 {_passed} 项,失败 {_failed} 项")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
