"""ffmpeg 抽帧与帧间差异检测(布局感知)。"""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import subprocess
import sys
from array import array
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageStat

from . import settings

# 帧差比较用的缩小尺寸,抗 JPEG 噪声又保留字幕变化信号。
# 128x32 在全画面裁剪(如 TAG_CROP 预设 0.03:0.02:0.02:0.02)下会把不同句子
# 糊成同样的条块——换段判定实测交叠率 0.53(同屏 0.998),与判据 0.5 只差毫厘,
# 导致换屏被判成"同页续写"、整屏字幕漏识别。256x64 下同一对帧降到 0.28。
DIFF_SIZE = (256, 64)


def frame_key(path: Path) -> str:
    """帧内容指纹(OCR/视觉整读缓存的键):帧图字节的 sha256 前 16 位。

    缓存键必须是**内容**而不是抽帧序号(frame_000001.jpg):序号只在「同一视频 +
    同一 crop/fps/start/end」下指向同一画面,换视频或改裁剪区后同序号帧内容完全
    不同。按内容寻址后旧条目自然不命中,不必再把影响画面的参数一项项枚举进缓存
    元数据(枚举不完备就会静默错配)。
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def video_size(video: Path) -> tuple[int, int]:
    """画面尺寸(已按 rotate 元数据旋转)。

    手机竖拍视频的编码尺寸是横的,rotation side_data 才能说明怎么摆;而
    ``frame_jpeg``/``<video>``/``crop`` 都按旋转后画面处理。只报裸 width/height
    时,打码页画布尺寸与抽帧尺寸不一致(实测 320x240 vs 240x320),框选坐标随之错位。
    """
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:stream_side_data=rotation",
            "-of",
            "json",
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    st = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    w, h = int(st.get("width") or 0), int(st.get("height") or 0)
    if w <= 0 or h <= 0:
        # 静默返回 0 会让打码页画布 0x0、坐标校验全部失去意义
        raise ValueError(f"读不出画面尺寸(没有视频流?):{video}")
    rot = 0
    for side in st.get("side_data_list") or []:
        if "rotation" in side:
            rot = int(float(side["rotation"]))
    if abs(rot) % 180 == 90:  # 90/270 度:宽高互换
        w, h = h, w
    return w, h


def has_audio(video: Path) -> bool:
    """视频里有没有音频流。

    打码的音量链硬写 ``[0:a]``(无 ``?``):无音轨视频一旦有条目调音量,
    ffmpeg 会因引用不存在的流直接失败,整次应用打码都出不来成品。
    """
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(video),
        ],
        capture_output=True,
        text=True,
    )
    return bool(r.stdout.strip())


def video_duration(video: Path) -> float:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(r.stdout.strip())


def extract_frames(
    video: Path,
    out_dir: Path,
    *,
    fps: float = 2.0,
    crop: str | float = "0.75:0.03:0.03:0.03",
    start: float | None = None,
    end: float | None = None,
    quiet: bool = False,
) -> list[Path]:
    """裁剪画面字幕区后按 fps 抽帧。

    `crop` 支持两种写法:
    - 单数字(如 0.25):取底部该占比高度,兼容旧用法;>=1.0 表示全屏不裁。
    - `上:下:左:右` 四边距(如 0.75:0.03:0.03:0.03):从各边裁掉该比例,
      保留中间区域。默认裁掉顶部 75% 留底部字幕带。

    `start`/`end`(秒)限定只处理该时间区间,用于避开片头/片尾(如片尾滚动的
    素材名单)等不含正片字幕的画面。
    """
    # 参数校验放在起 ffmpeg 之前:end<start 会拼出 -t 负数让 ffmpeg 报一屏错,
    # start 为负会被 ffmpeg 接受但从 0 开始抽,而调用方仍按负 offset 记时间轴 → 全片偏移
    if start is not None and start < 0:
        raise ValueError(f"start 不能为负,得到 {start}")
    if end is not None and end < 0:
        raise ValueError(f"end 不能为负,得到 {end}")
    if end is not None and start is not None and end <= start:
        raise ValueError(f"end 必须大于 start,得到 start={start} end={end}")
    out_dir.mkdir(parents=True, exist_ok=True)
    # 清掉同目录上一轮的帧:本函数返回的是目录里全部 frame_*.jpg,复用目录
    # (更短的区间/更低的 fps)会把旧帧当成新帧返回,时间轴整体错位
    for stale in out_dir.glob("frame_*.jpg"):
        stale.unlink()
    pattern = str(out_dir / "frame_%06d.jpg")
    text = str(crop)
    if ":" in text:  # 上:下:左:右 四边距
        parts = [float(v) for v in text.split(":")]
        if len(parts) != 4 or not all(0 <= v < 1 for v in parts):
            raise ValueError(f"crop 四边距应为 0~1 的 上:下:左:右,得到 {crop}")
        top, bottom, left, right = parts
        if top + bottom >= 1 or left + right >= 1:
            raise ValueError(f"crop 边距之和过大,得到 {crop}")
        vf = (
            f"crop=iw*{1 - left - right:.6f}:ih*{1 - top - bottom:.6f}:"
            f"iw*{left:.6f}:ih*{top:.6f},fps={fps}"
        )
    else:
        crop_ratio = float(text)
        if crop_ratio >= 1.0:
            vf = f"fps={fps}"
        else:
            if not 0 < crop_ratio <= 1:
                raise ValueError(f"crop_ratio 必须在 (0,1] 内,得到 {crop_ratio}")
            vf = f"crop=iw:ih*{crop_ratio}:0:ih*(1-{crop_ratio}),fps={fps}"
    cmd = [settings.binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y"]
    if not quiet:
        cmd.append("-stats")  # 进度统计(stderr),批量模式由状态板统一展示故省略
    if start is not None:
        cmd += ["-ss", str(start)]
    cmd += ["-i", str(video)]
    if end is not None:
        cmd += ["-t", str(end - (start or 0))]
    cmd += ["-threads", str(settings.ffmpeg_threads()), "-vf", vf, "-q:v", "2", pattern]
    import collections
    import re
    import sys

    from . import utils

    # 流式读 stderr:非 quiet 时把 ffmpeg 的 -stats 进度实时转出,
    # 同时缓存尾部若干行,失败时连同完整命令写入 logs/debug-<日期>.log(--debug)。
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:  # ffmpeg 不存在等
        utils.dbg(
            {"stage": "extract", "evt": "ffmpeg_oserror", "cmd": cmd, "err": str(e)}
        )
        raise
    tail: collections.deque[str] = collections.deque(maxlen=400)
    buf = b""
    while True:
        data = proc.stderr.read(4096)
        if not data:
            break
        buf += data
        parts = re.split(rb"[\r\n]", buf)
        buf = parts.pop()
        for p in parts:
            line = p.decode("utf-8", "replace").strip()
            if not line:
                continue
            tail.append(line)
            if not quiet:
                # ffmpeg -stats 的进度行用 \r 原位刷新,错误行用换行单独显示
                print(
                    line,
                    end="\r" if line.startswith("frame=") else "\n",
                    file=sys.stderr,
                )
    if buf.strip():
        tail.append(buf.decode("utf-8", "replace").strip())
    rc = proc.wait()
    if rc != 0:
        utils.dbg(
            {
                "stage": "extract",
                "evt": "ffmpeg_error",
                "returncode": rc,
                "cmd": cmd,
                "stderr": "\n".join(tail),
            }
        )
        raise subprocess.CalledProcessError(rc, cmd, None, "\n".join(tail))
    return sorted(out_dir.glob("frame_*.jpg"))


def _binary_mask(image: Image.Image, *, bright_th: int = 170) -> Image.Image:
    """全分辨率二值文字掩膜(0/255),text_mask 用。"""
    rgb = image.convert("RGB")
    r, g, b = rgb.split()
    vivid = ImageChops.lighter(ImageChops.lighter(r, g), b)  # 每像素 max(R,G,B)
    blurred = vivid.filter(ImageFilter.GaussianBlur(radius=6))
    local = ImageChops.subtract(vivid, blurred)  # 局部对比度(文字为正)
    # 阈值 25:文字笔画局部对比远高于半透明框透出的条纹纹理(实测两者差一个
    # 数量级),单独该条件即可分离文字与背景,暗文字(混光后 vivid≈160)也不漏
    binary = local.point(lambda p: 255 if p >= 25 else 0)
    # 亮度门槛:白色文字远高于此,而半透明字幕框的条纹动画、边框装饰、
    # 背景中低亮度纹理都被剔除——否则剧烈动画场景(如条纹闪烁的对话框)里
    # 静止文字的掩膜会被噪声淹没,静态判定完全失效导致吞段。
    # 核心掩膜用更高门槛 210:亮背景场景(天空/火焰)的噪声 vivid 多落在
    # 170~210,唯有白字核心能干净分离,供换段判定使用。
    # 暗场景(画面中位 vivid<130,如暗底灰白字)门槛自适应降到 中位×1.4,
    # 否则暗字(vivid 中位≈130)被 170 门槛整体打掉导致掩膜破碎;火焰等
    # 高局部对比噪声用低色度条件(暗白字 R≈G≈B,火焰 R≫B)剔除。
    if bright_th >= 210:
        gate = bright_th
    else:
        hist = vivid.histogram()
        acc, total, p50 = 0, sum(hist), 0
        for i, c in enumerate(hist):
            acc += c
            if acc * 2 >= total:
                p50 = i
                break
        gate = bright_th if p50 >= 130 else min(bright_th, int(p50 * 1.4))
    bright = vivid.point(lambda p: 255 if p >= gate else 0)
    if gate < bright_th:  # 仅暗场景:放行暗而低饱和的像素(暗白字)
        chroma = ImageChops.subtract(
            vivid, ImageChops.darker(ImageChops.darker(r, g), b)
        )
        dim_white = chroma.point(lambda p: 255 if p <= 45 else 0)
        bright = ImageChops.lighter(bright, dim_white)
    binary = ImageChops.multiply(binary, bright)
    # 中值滤波去掉孤立噪点,笔画(2px 以上)保留
    binary = binary.filter(ImageFilter.MedianFilter(3))
    # 膨胀一格:桥接文字上掠过的扫描线暗纹、把滚动的虚线边框连成实线
    # (实线恒在→被 strip_static 剔除),静止区的差异信号随之归零
    binary = binary.filter(ImageFilter.MaxFilter(3))
    if ImageStat.Stat(binary).mean[0] < 0.5:
        if bright_th >= 210:
            return binary  # 核心掩膜允许为空(无白字),不做兜底
        # 兜底:高通会把大面积实心块(纯色画面/整屏字幕卡)内部清零;若局部
        # 掩膜几乎为空,回退到全局阈值(max 通道均值 + 余量,夹在 [80,240]),
        # 保证纯色帧之间仍有差异信号。
        hist = vivid.histogram()
        mean = sum(i * h for i, h in enumerate(hist)) / max(1, sum(hist))
        thresh = min(240, max(80, mean + 40))
        binary = vivid.point(lambda p: 255 if p >= thresh else 0)
    return binary


def text_mask(image: Image.Image) -> Image.Image:
    """把一帧转成"文字掩膜":文字像素为 255,背景为 0。

    用 **max(R,G,B) 通道**而非灰度:白字以及鲜红/黄/蓝/绿等重点词都能被当成"文字"
    (灰度会把纯红≈76、纯蓝≈29 压暗而漏掉)。

    局部对比度:原图减去高斯模糊后的"背景估计",只留高频的文字笔画。
    半透明底框是低频大面积色块,减法后被抵消,不会再被当成文字;框的灰度
    随背后画面波动也不影响掩膜。局部对比阈值取 25:文字笔画与模糊背景的差
    远高于条纹纹理的差。先按原始分辨率二值化,再按面积平均缩到
    `DIFF_SIZE`(见 `_shrink_mask`),掩膜只有 0/255,比较结果稳定。
    """
    return _shrink_mask(_binary_mask(image))


def core_mask(image: Image.Image) -> Image.Image:
    """高门槛"文字核心掩膜":只留白字核心,供换段判定。

    亮背景场景(明亮天空、火焰、高对比动画)的主掩膜会被背景噪声淹没,
    旧文字消失时的"消失比例"被稀释而无法触发换段。核心掩膜把门槛提到
    210,实测能把这些场景的背景完全剔除、只留文字笔画。暗文字(vivid<210)
    在此掩膜中为空,换段判定自动退化为不触发,与旧行为一致。
    """
    return _shrink_mask(_binary_mask(image, bright_th=210))


def _shrink_mask(binary: Image.Image) -> Image.Image:
    """二值掩膜缩到 `DIFF_SIZE`,再按 127 阈值还原成 0/255。

    用 LANCZOS 而不是 NEAREST:缩小时 NEAREST 直接丢像素,细笔画(半屏小字)
    整行消失,不同句子在掩膜上长得一样;面积平均后再二值化能保住笔画位置,
    换段判定才分得开。`_pixel_hits`/`mask_diff` 都只依赖 0/255,语义不变。
    """
    return binary.resize(DIFF_SIZE, Image.Resampling.LANCZOS).point(
        lambda p: 255 if p > 127 else 0
    )


def _mask_pair(p: Path) -> tuple[Image.Image, Image.Image]:
    """子进程入口:一帧的主掩膜+核心掩膜(每帧只打开一次)。"""
    with Image.open(p) as im:
        return text_mask(im), core_mask(im)


def _parallel(fn, paths: list[Path], label: str, quiet: bool = False):
    """多进程并行生成掩膜,进程数按机器核数自适应;帧少时退回单进程。"""
    from .progress import Reporter

    rep = Reporter(quiet=quiet)
    n = len(paths)
    workers = settings.cpu_workers(n)
    if workers <= 1:
        return [fn(p) for p in paths]
    chunk = max(1, n // (workers * 4))
    out: list = [None] * n
    done = 0
    # POSIX 上显式用 fork:CPython 3.14 起默认改成 forkserver,宿主脚本没有
    # `if __name__ == "__main__"` 守卫时子进程会重新导入主模块 → RuntimeError/
    # ConnectionResetError。这里只做纯函数式的掩膜计算,无继承问题。
    # Windows/macOS 没有 fork(或不可靠),沿用平台默认(spawn)。
    if sys.platform == "win32" or sys.platform == "darwin":
        pool = ProcessPoolExecutor(max_workers=workers)
    else:
        pool = ProcessPoolExecutor(
            max_workers=workers, mp_context=multiprocessing.get_context("fork")
        )
    with pool as ex:
        for i, res in enumerate(ex.map(fn, paths, chunksize=chunk)):
            out[i] = res
            done += 1
            rep.line(f"{label} {done}/{n}")
    rep.close()
    return out


def text_core_masks(paths: list[Path], quiet: bool = False):
    """批量生成主掩膜与核心掩膜(多进程并行)。"""
    pairs = _parallel(_mask_pair, paths, "生成掩膜", quiet)
    masks = [m for m, _ in pairs]
    cores = [c for _, c in pairs]
    return masks, cores


def text_residual_fp(image: Image.Image) -> bytes:
    """局部对比灰度指纹(未二值化、无亮度门槛),供 OCR 去重碰撞复核。

    低对比暗字(vivid<170)会被 _binary_mask 的亮度门槛剔除,导致两个
    不同画面(如片头说明卡与片尾おまけ卡,都是深底居中暗字+相同人物)
    的文字掩膜字节完全相同。该指纹保留暗字的局部对比信号,能区分这类
    画面;对背景运动敏感是代价,但正确性优先。
    """
    rgb = image.convert("RGB")
    r, g, b = rgb.split()
    vivid = ImageChops.lighter(ImageChops.lighter(r, g), b)
    local = ImageChops.subtract(vivid, vivid.filter(ImageFilter.GaussianBlur(radius=6)))
    fp = local.resize(DIFF_SIZE, Image.Resampling.BILINEAR)
    return fp.point(lambda p: p // 16).tobytes()


def _pixel_hits(masks: list[Image.Image]) -> array:
    """逐像素统计各掩膜为 255 的帧数(等价 numpy `stack.mean()` 的分子)。

    掩膜是纯 0/255 的 L 图(见 `text_mask`/`core_mask`),把每帧压成 0/1 后当
    一个大整数整体相加即可;单字节槽最多容纳 255 帧,故每 255 帧把进位展开到
    32 位数组。纯标准库实现(不依赖 numpy),与 numpy 参考实现逐像素一致。
    """
    size = masks[0].size
    if any(m.size != size for m in masks):
        raise ValueError("strip_static: 掩膜尺寸不一致")
    one = bytes([0] * 255 + [1])  # 0/255 -> 0/1;纯二值输入,中间值会被忽略
    n_px = size[0] * size[1]
    total = array("I", bytes(n_px * 4))
    pending = 0
    count = 0
    for m in masks:
        pending += int.from_bytes(m.tobytes().translate(one), "little")
        count += 1
        if count == 255:  # 单字节槽将满:展开进位后重新计数
            flat = pending.to_bytes(n_px, "little")
            total = array("I", (a + b for a, b in zip(total, flat)))
            pending, count = 0, 0
    if count:
        flat = pending.to_bytes(n_px, "little")
        total = array("I", (a + b for a, b in zip(total, flat)))
    return total


def strip_static(masks: list[Image.Image], ratio: float = 0.8) -> list[Image.Image]:
    """剔除全程静止的像素(如字幕区内固定水印)。

    对所有帧掩膜逐像素求平均,占比 > `ratio` 的像素视为始终存在的水印,
    从每个掩膜中减去。水印永不消失,会把换段/事后合并的"消失比例"分母
    撑大(消失的只有旧字幕文字),导致整句替换被误判为"打字续写"而吞段。
    """
    if len(masks) < 2:
        return masks
    thr = ratio * len(masks)  # 命中帧数阈值(mean > ratio*255 的等价式)
    static = bytes(255 if c > thr else 0 for c in _pixel_hits(masks))
    if not any(static):
        return masks
    static_img = Image.frombytes("L", masks[0].size, static)
    return [ImageChops.subtract(m, static_img) for m in masks]


def mask_diff(a: Image.Image, b: Image.Image) -> float:
    """两张"文字掩膜"的平均绝对差(0-255)。"""
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]


def frame_diff(a: Path, b: Path) -> float:
    """两帧"文字掩膜"的平均绝对差(0-255)。

    只比较**文字像素**:字幕带内的背景亮度波动、半透明底、压缩噪声都被阈值滤掉,
    只有字幕的增删/切换才产生差异。这样即使字幕带里混入轻微动态也不会误判为"变化"。
    """
    with Image.open(a) as ia, Image.open(b) as ib:
        return mask_diff(text_mask(ia), text_mask(ib))
