"""自动去人(deman):肤色 + 像素分布检测,产出与 masks.json 同构的覆盖条目。

对输入视频按固定粒度抽样,用肤色判据 + 像素分布判据定位肤色区域,按时间相邻与
空间邻接合并成区间条目;结果写 `<work>/.jpsub/masks.auto.json`(与手工
`masks.json`、`masks.sensitive.json` 相互独立),再由 `jpsub maskapply` 应用。

numpy 是可选依赖(`jpsub[auto]`),只在 `detect_masks` 入口处校验,import 本模块
不会拉起 numpy 与网页骨架。

依赖方向:`deman` → `masks`(条目类型)、`frames`(ffprobe/抽帧)、`workdir`
(masks.auto.json 落点);不依赖 `mask`(打码 UI)与 `webapp`。
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from . import workdir
from .frames import video_duration, video_size
from .masks import MaskEntry

if TYPE_CHECKING:  # numpy 是可选依赖:只给注解用,运行期由 _require_numpy() 提供
    import numpy as np


def auto_masks_path(video: Path) -> Path:
    """自动检测结果:与手工 masks.json 同目录的独立文件(不覆盖手工清单)。"""
    return workdir.WorkDir.of(video).masks.with_name(AUTO_NAME)


AUTO_NAME = "masks.auto.json"  # 与手工 masks.json、masks.sensitive.json 相互独立


_SKIN_BLOCK = 8  # 连通性判定用的网格块边长(像素)
_SKIN_BLOCK_FRAC = (
    0.35  # 网格块被判为肤色的最低肤色像素占比(单块 .any() 会把零星噪点连成整屏)
)
_SKIN_MIN_AREA_FRAC = 0.003  # 连通组最低肤色像素占比
_SKIN_MAX_BOX_FRAC = 0.58  # 连通组外接矩形占整帧面积上限(站立真人等大面积肤色区域可达半屏;保留 <60% 不整屏底线)
_SKIN_MAX_ENTRY_FRAC = 0.58  # 合并后区间条目占整帧面积上限(保留 <60% 不整屏底线)
_SKIN_MIN_FILL = 0.18  # 外接矩形内的肤色填充率下限
_SKIN_MIN_GRAD = 3.0  # 区域平均灰度梯度下限(真实影像有噪点;纯色渲染面接近 0)
_SKIN_MAX_GRAD = 30.0  # 区域平均灰度梯度上限(泥土/砖墙等斑驳纹理会被排除)
_SKIN_MAX_LUM = 210.0  # 区域亮度上限(过亮的高光/白墙不是肤色)
_SKIN_MAX_LUM_STD = 60.0  # 区域亮度标准差上限
_SKIN_MAX_SAT = 0.62  # HSV 饱和度上限(过饱和的橙红物体不是真人肤色)
_SKIN_CB_MIN = 77  # YCbCr 的 Cb 下限(偏青的冷色不是肤色)
_SKIN_MARGIN = 0.2  # 外接矩形外扩比例
_SKIN_MIN_MARGIN = 12  # 外扩像素下限
_SKIN_TRACK_IOU = 0.3  # 相邻采样秒归入同一区间的矩形 IoU 下限
_SKIN_EFFECT = "color:000000"  # 与手工基线一致:纯黑覆盖


def _require_numpy():
    """取 numpy;未安装时给出可执行的安装指引。

    自动去人是可选依赖(`jpsub[auto]`),其余打码功能(手工选取器、
    maskapply、敏感词打码)只用 Pillow,不装 numpy 也能跑。
    """
    try:
        import numpy as np
    except ImportError:
        raise SystemExit(
            '自动去人需要 numpy(可选依赖)。安装:`pip install "jpsub[auto]"` 或 `pip install numpy`'
        ) from None
    return np


def _skin_mask(rgb) -> np.ndarray:
    """肤色掩膜:RGB 规则与 YCbCr 规则取并集(任一命中即算肤色)。

    阈值整体下调以纳入深色/阴影/暖色调皮肤(旧版两规则取交集 + 高阈值会漏掉暗肤色);
    仍要求像素偏暖(R 不低于 G、B)以排除中性灰/冷色区域。
    """
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(2), rgb.min(2)
    rgb_rule = (
        (r > 60)
        & (g > 30)
        & (b > 15)
        & ((mx - mn) > 10)
        & (r >= g)
        & (r >= b)
        & ((r - b) > 5)
    )
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b
    ycc = (cr >= 130) & (cr <= 180) & (cb >= _SKIN_CB_MIN) & (cb <= 135) & (y > 35)
    return rgb_rule | ycc


def _skin_regions(rgb) -> list[tuple[int, int, int, int]]:
    """单帧肤色区域:肤色掩膜 -> 块连通 -> 填充率/纹理/亮度筛选 -> 外扩,返回矩形框。

    像素分布判据(填充率、灰度梯度、亮度标准差)用来把「米色建筑、泥土」这类
    颜色像皮肤但呈斑驳纹理的大面积背景排除掉,只留下成片平滑的肤色区域。
    """
    h, w = rgb.shape[:2]
    np = _require_numpy()
    m = _skin_mask(rgb)
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    grad = np.zeros_like(lum)
    grad[:, :-1] += np.abs(np.diff(lum, axis=1))
    grad[:-1, :] += np.abs(np.diff(lum, axis=0))
    mx_ch = rgb.max(2).astype(np.float64)
    sat = np.where(mx_ch > 0, (mx_ch - rgb.min(2)) / np.maximum(mx_ch, 1.0), 0.0)
    b = _SKIN_BLOCK
    gh, gw = h // b, w // b
    if not gh or not gw:
        return []
    grid = (
        m[: gh * b, : gw * b].reshape(gh, b, gw, b).sum(axis=(1, 3))
        >= _SKIN_BLOCK_FRAC * b * b
    )
    seen = np.zeros_like(grid)
    boxes: list[tuple[int, int, int, int]] = []
    for sy in range(gh):
        for sx in range(gw):
            if not grid[sy, sx] or seen[sy, sx]:
                continue
            seen[sy, sx] = True
            stack = [(sy, sx)]
            cells = []
            while stack:
                cy, cx = stack.pop()
                cells.append((cy, cx))
                for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                    if (
                        0 <= ny < gh
                        and 0 <= nx < gw
                        and grid[ny, nx]
                        and not seen[ny, nx]
                    ):
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            y0 = min(c[0] for c in cells) * b
            y1 = (max(c[0] for c in cells) + 1) * b
            x0 = min(c[1] for c in cells) * b
            x1 = (max(c[1] for c in cells) + 1) * b
            sub = m[y0:y1, x0:x1]
            area = int(sub.sum())
            if area < _SKIN_MIN_AREA_FRAC * w * h:
                continue
            bh, bw = y1 - y0, x1 - x0
            if bw * bh > _SKIN_MAX_BOX_FRAC * w * h:
                continue
            if area / (bw * bh) < _SKIN_MIN_FILL:
                continue
            g_mean = float(grad[y0:y1, x0:x1][sub].mean())
            if g_mean < _SKIN_MIN_GRAD or g_mean > _SKIN_MAX_GRAD:
                continue
            if float(lum[y0:y1, x0:x1][sub].mean()) > _SKIN_MAX_LUM:
                continue
            if float(lum[y0:y1, x0:x1][sub].std()) > _SKIN_MAX_LUM_STD:
                continue
            if float(sat[y0:y1, x0:x1][sub].mean()) > _SKIN_MAX_SAT:
                continue
            mx_ = max(_SKIN_MIN_MARGIN, int(_SKIN_MARGIN * bw))
            my_ = max(_SKIN_MIN_MARGIN, int(_SKIN_MARGIN * bh))
            # 外扩不得让本已较大的区域(如占屏半数的站立真人)突破「不整屏」上限,
            # 否则整块区域会被后续合并阶段丢弃而漏检;此时按剩余额度收缩外扩量。
            max_area = _SKIN_MAX_ENTRY_FRAC * w * h
            while (bw + 2 * mx_) * (bh + 2 * my_) > max_area and (mx_ > 0 or my_ > 0):
                if mx_ >= my_ and mx_ > 0:
                    mx_ -= 1
                elif my_ > 0:
                    my_ -= 1
            x0p, y0p = max(0, x0 - mx_), max(0, y0 - my_)
            x1p, y1p = min(w, x1 + mx_), min(h, y1 + my_)
            if (x1p - x0p) * (y1p - y0p) > max_area:
                continue
            boxes.append((x0p, y0p, x1p - x0p, y1p - y0p))
    return boxes


def _rect_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    """两矩形相交面积(不相交为 0)。"""
    return max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(
        0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    )


def _rect_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """两矩形交并比(用于判断相邻采样秒是否还是同一个区域)。"""
    inter = _rect_overlap(a, b)
    if not inter:
        return 0.0
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union else 0.0


def _union_rect(a: tuple[int, int, int, int], b: tuple[int, int, int, int]):
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1 = max(a[0] + a[2], b[0] + b[2])
    y1 = max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


def _sample_frames(video: Path, w: int, h: int, fps: float):
    """按 fps 抽样解码视频,逐帧 yield 原始 RGB(单次 ffmpeg 进程,不落盘中间帧)。"""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(video),
        "-vf",
        f"fps={fps:g}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    n = w * h * 3
    np = _require_numpy()  # 自动去人的可选依赖:入口处一次性校验
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    try:
        idx = 0
        while True:
            buf = proc.stdout.read(n)
            if len(buf) < n:
                break
            yield (
                idx,
                np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 3).astype(np.int16),
            )
            idx += 1
        err = (
            proc.stderr.read().decode("utf-8", "replace").strip() if proc.stderr else ""
        )
        if idx == 0:
            raise SystemExit(f"错误:无法解码视频 {video}\n{err}")
    finally:
        proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        proc.wait()


def detect_masks(
    video: Path, fps: float = 1.0, show_progress: bool = True
) -> list[MaskEntry]:
    """抽样检测肤色区域:连续命中的采样秒按空间邻接合并为区间条目(与 masks.json 同构)。"""
    if not video.exists():
        raise SystemExit(f"错误:视频不存在:{video}")
    w, h = video_size(video)
    boxes_n: list[tuple[int, tuple[int, int, int, int]]] = []
    edges: list[tuple[int, int]] = []
    prev: list[int] = []
    total = int(video_duration(video) * fps) if show_progress else 0
    bar = None
    if show_progress:
        try:
            from tqdm import tqdm
        except ImportError:  # 进度条非功能前提:缺 tqdm 时静默降级
            tqdm = None
        if tqdm is not None:
            bar = tqdm(total=total, unit="帧", desc="自动去人检测")
    for idx, rgb in _sample_frames(video, w, h, fps):
        cur: list[int] = []
        for box in _skin_regions(rgb):
            boxes_n.append((idx, box))
            cur.append(len(boxes_n) - 1)
        for i in cur:
            for j in prev:
                if _rect_iou(boxes_n[i][1], boxes_n[j][1]) >= _SKIN_TRACK_IOU:
                    edges.append((i, j))
        prev = cur
        if bar is not None:
            bar.update(1)
    if bar is not None:
        bar.close()
    return _merge_tracks(boxes_n, edges, 1.0 / fps, (w, h))


def _merge_tracks(
    boxes_n: list[tuple[int, tuple[int, int, int, int]]],
    edges: list[tuple[int, int]],
    step: float,
    frame_wh: tuple[int, int],
) -> list[MaskEntry]:
    """把逐秒检出的框按时间相邻 + 空间相交聚成区间条目(避免逐秒碎片)。

    合并后的外接矩形一旦超过整帧一半,判为「跨半屏」的成片误覆盖而丢弃(宁可漏检)。
    """
    frame_area = frame_wh[0] * frame_wh[1]
    parent = list(range(len(boxes_n)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    groups: dict[int, list[int]] = {}
    for i in range(len(boxes_n)):
        groups.setdefault(find(i), []).append(i)
    entries: list[MaskEntry] = []
    for idxs in groups.values():
        # 同组帧按时间序贪心累积并集:加入下一帧会使并集外接矩形超过「不整屏」上限时,
        # 先输出当前区间再以该帧开启新区间(而非整段丢弃或只留单帧),兼顾覆盖与合并。
        limit = _SKIN_MAX_ENTRY_FRAC * frame_area
        rect: tuple[int, int, int, int] | None = None
        first = last = 0
        for i in sorted(idxs, key=lambda k: boxes_n[k][0]):
            fi, ri = boxes_n[i]
            if rect is None:
                rect, first, last = ri, fi, fi
                continue
            cand = _union_rect(rect, ri)
            if cand[2] * cand[3] > limit:
                entries.append(
                    MaskEntry(
                        start=first * step,
                        end=(last + 1) * step,
                        x=rect[0],
                        y=rect[1],
                        w=rect[2],
                        h=rect[3],
                        effect=_SKIN_EFFECT,
                    )
                )
                rect, first, last = ri, fi, fi
            else:
                rect, last = cand, fi
        if rect is not None and rect[2] * rect[3] <= limit:
            entries.append(
                MaskEntry(
                    start=first * step,
                    end=(last + 1) * step,
                    x=rect[0],
                    y=rect[1],
                    w=rect[2],
                    h=rect[3],
                    effect=_SKIN_EFFECT,
                )
            )
    return sorted(entries, key=lambda m: (m.start, m.x, m.y))
