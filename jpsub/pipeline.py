"""流水线阶段:抽帧识别(extract)、AI 翻译(translate)、字幕渲染(render)、整条链路(run)。

调用方构造请求对象,直接拿到工作目录或产物路径;阶段内部不读命令行、不依赖 argparse。
命令行(`jpsub.cli`)、本地网页入口(`home` / `edit`)与批量脚本(`batch`)都只是 adapter:
它们把命令行参数或 HTTP 请求转成请求对象。

依赖方向:`cli / home / edit / batch → pipeline → frames / ocr / ai / ass / handoff / segment`。
本 module 不 import `jpsub.cli`。
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image

from . import (
    ai,
    ass,
    frames,
    handoff,
    segment,
    settings,
    trigger,
    utils,
    voice,
    workdir,
)
from .cache import TranslationCache

# ---- 请求对象 ----
# settings 派生的默认值用 default_factory,在构造时读取(与 argparse 在 parse 时读取一致)。


@dataclass
class ExtractRequest:
    """抽帧 → 关键帧筛选 → OCR → screens.json。"""

    video: Path
    work: Path | None = None  # None = 按视频路径推导(workdir.WorkDir.of)
    fps: float = field(default_factory=lambda: settings.FPS)
    crop: str = field(default_factory=lambda: settings.CROP)  # 已由 resolve_crop 生效
    start: float | None = None
    end: float | None = None
    preview: bool = False  # 只抽帧不 OCR(--extract-only)
    selected_only: bool = False  # 只保留关键帧(--selected-only)
    force: bool = False
    similarity: float = field(default_factory=lambda: settings.SIMILARITY)
    diff_threshold: float = field(default_factory=lambda: settings.DIFF_THRESHOLD)
    settle_frames: int = field(default_factory=lambda: settings.SETTLE_FRAMES)
    max_run: int = field(default_factory=lambda: settings.MAX_RUN)
    cache: Path | None = None  # 翻译缓存路径(None = 工作目录内)
    engine: object | None = None  # OCR 引擎;None = 按 settings 构造
    # 视觉整读(--vision):关键帧一帧一张图交给视觉模型,一个对话里按顺序直接产出原文+译文,
    # 不调用百度 OCR。下列 API 配置留空时按 .env 当前组解析
    vision: bool = False
    cfg: dict | None = None
    api_base: str | None = None
    api_key: str | None = None
    model: str | None = None
    prompt_file: str | None = None
    glossary: Path | None = None
    # 长文三态(同 TranslateRequest.long):视觉整读按它选每批图数,None=按 TAG_LONG 判定
    long: bool | None = None
    quiet: bool = False
    progress: object | None = None  # 可选 OCR 进度回调(done,total),主页任务板用


@dataclass
class TranslateRequest:
    """screens.json 的待翻句子 → AI → 写回 screens.json 与缓存。"""

    work: Path | None = None  # None = 由 video 推断(主页「翻译」只带视频路径)
    video: Path | None = None
    cfg: dict | None = None  # 完整 API 配置;None = 由 api_* 与 .env 当前组解析
    api_base: str | None = None
    api_key: str | None = None
    model: str | None = None
    cache: Path | None = None
    force: bool = False
    # 长文模式三态:None=未指定(TAG_LONG 标签可自动启用),True/False=显式指定
    # (显式 False 压过标签命中,见 translate 里的 long_flag)
    long: bool | None = None
    comment: str | None = None
    glossary: Path | None = None  # 额外的名词对照表文件
    src_lang: str | None = None
    to_lang: str | None = None
    prompt_file: str | None = None
    batch_size: int = field(default_factory=lambda: settings.BATCH_SIZE)
    quiet: bool = False
    progress: object | None = None  # 可选的进度回调(batch 模式用)


@dataclass
class RenderRequest:
    """screens.json + 缓存 → ASS / BCC。"""

    work: Path
    output: Path | None = None  # None = 工作目录内以条目名命名的 .ass
    bcc: bool = False
    cache: Path | None = None
    font: str = field(default_factory=lambda: settings.FONT)
    font_size: int = field(default_factory=lambda: settings.FONT_SIZE)
    quiet: bool = False


@dataclass
class RunRequest:
    """整条链路:extract →(有新句则 translate)→(批量/烧录则 render)→ 烧录或打开调整器。"""

    extract: ExtractRequest
    translate: TranslateRequest | None = None  # None = 不翻译(--notrans / 预览)
    render: RenderRequest | None = None  # None = 单视频模式交给译文调整器
    burn: bool = False
    batch: bool = False
    # 翻译完是否同步打开译文调整器。CLI 期望打开并阻塞到用户关窗;网页任务必须关掉,
    # 否则 editor() 会一直占着主页唯一的任务线程,后续任务全部无限排队
    open_editor: bool = True


# ---- OCR ----


def make_engine():
    """单进程 OCR 引擎(按 settings 的 provider 构造)。"""
    from .ocr import make_engine as _make

    return _make()


def _ocr_one(engine, path: Path) -> str:
    return engine.run(path)


def ocr_many(engine, paths: list[Path], quiet: bool = False, on_item=None) -> list[str]:
    from . import ocr as _ocr_mod
    from .progress import Reporter

    rep = Reporter(quiet=quiet)
    n = len(paths)
    if hasattr(engine, "run_many"):  # 支持多帧合并识别(按次计费省额度)
        out = engine.run_many(
            paths,
            on_item=lambda i, t: (
                rep.line(f"OCR {min(i + 1, n)}/{n}"),
                on_item(i, t) if on_item else None,
            ),
        )
        rep.close()
        if _ocr_mod.REQUESTS:
            print(f"OCR 消耗 {_ocr_mod.REQUESTS} 次请求(百度月额度 3500 次/月)")
        return out
    out: list[str] = []
    for i, p in enumerate(paths):
        out.append(_ocr_one(engine, p))
        if on_item:
            on_item(i, out[-1])
        rep.line(f"OCR {i + 1}/{n}")
    rep.close()
    if _ocr_mod.REQUESTS:
        print(f"OCR 消耗 {_ocr_mod.REQUESTS} 次请求(百度月额度 3500 次/月)")
    return out


def ocr_dedup(
    engine,
    items: list[tuple[bytes, Path]],
    on_text=None,
    progress=None,
) -> list[str]:
    """按文字掩膜去重:同一画面复用已识别文本,只为新画面跑推理。

    `items` 是 [(掩膜字节, 帧路径), ...],返回与 items 等长的文本列表。
    on_text(帧路径, 文本) 每识别完一帧回调一次,供上层增量落盘缓存。
    progress(已完成帧数, 去重后总帧数) 供主页任务板显示 OCR 进度。

    粗掩膜可能把不同画面压成同一字节(如深底居中暗字的说明卡,暗字被
    亮度门槛剔除后只剩相同的人物轮廓),故对掩膜碰撞组再用未二值化的
    局部对比指纹(text_residual_fp)复核,避免把 A 帧文本错配给 B 帧。
    """
    coarse_n: dict[bytes, int] = {}
    for k, _ in items:
        coarse_n[k] = coarse_n.get(k, 0) + 1
    fp_cache: dict[Path, bytes] = {}

    def final_key(k: bytes, p: Path) -> bytes:
        if coarse_n[k] == 1:
            return k
        if p not in fp_cache:
            fp_cache[p] = frames.text_residual_fp(Image.open(p))
        return k + b"\x00" + fp_cache[p]

    keys = [final_key(k, p) for k, p in items]
    uniq: list[bytes] = []
    path_of: dict[bytes, Path] = {}
    for k, (_, p) in zip(keys, items):
        if k not in path_of:
            path_of[k] = p
            uniq.append(k)

    def _item(i: int, t: str) -> None:
        if on_text:
            on_text(path_of[uniq[i]], t)
        if progress:
            progress(i + 1, len(uniq))

    texts = ocr_many(engine, [path_of[k] for k in uniq], on_item=_item)
    saved = len(items) - len(uniq)
    if saved:
        print(f"重复画面去重:识别 {len(uniq)}/{len(items)} 帧,省 {saved} 次 OCR")
    mapping = dict(zip(uniq, texts))
    return [mapping[k] for k in keys]


def select_keyframes(
    req: ExtractRequest, extract_dir: Path, quiet: bool = False
) -> tuple[list[Path], list[tuple[int, int, int]], list, list, float, float]:
    """抽帧 -> 文字掩膜 -> 停顿触发筛选关键帧。

    返回 (paths, spans, masks, cores, frame_dur, offset),供单视频与批量模式复用。
    """
    utils.dbg(
        {
            "stage": "extract",
            "evt": "params",
            "video": str(req.video),
            "fps": req.fps,
            "crop": req.crop,
            "start": req.start,
            "end": req.end,
            "diff_threshold": req.diff_threshold,
            "settle_frames": req.settle_frames,
            "max_run": req.max_run,
        }
    )
    t_extract = time.monotonic()
    paths = frames.extract_frames(
        req.video,
        extract_dir,
        fps=req.fps,
        crop=req.crop,
        start=req.start,
        end=req.end,
        quiet=quiet,
    )
    if not paths:
        raise SystemExit("错误:没有抽到任何帧,检查视频与 --fps/--crop/--start/--end")
    frame_dur = 1.0 / req.fps
    offset = req.start or 0.0  # 时间轴对齐到原始视频
    if not quiet:
        print(
            f"抽到 {len(paths)} 帧 (crop={req.crop}, "
            f"抽帧 {time.monotonic() - t_extract:.1f}s)"
        )
    utils.dbg(
        {
            "stage": "extract",
            "evt": "frames",
            "n": len(paths),
            "frame_dur": frame_dur,
            "offset": offset,
            "first": paths[0].name,
            "last": paths[-1].name,
        }
    )

    # 停顿触发选关键帧,短停顿合并,只识别每段静止末帧
    # cores:高门槛文字核心掩膜,换段判定不受亮背景噪声稀释
    masks, cores = frames.text_core_masks(paths, quiet=quiet)
    masks, cores = frames.strip_static(masks), frames.strip_static(cores)
    diffs = trigger.mask_diffs(masks)
    spans = trigger.select_keyframes(
        diffs,
        change_threshold=req.diff_threshold,
        settle_frames=req.settle_frames + 1,
        max_run=req.max_run,
        merge_short_pauses=True,
        masks=masks,
        cores=cores,
    )
    _dbg_spans(spans, paths)
    return paths, spans, masks, cores, frame_dur, offset


def _dbg_spans(spans, paths):
    """记录关键帧筛选结果(段边界/关键帧),供 --debug 复查时间轴。"""
    utils.dbg(
        {
            "stage": "trigger",
            "evt": "spans",
            "n": len(spans),
            "spans": [
                [s, e, k, paths[k].name if 0 <= k < len(paths) else None]
                for s, e, k in spans
            ],
        }
    )


# 长文拆句分时长的句末停顿等价字数:一个句末标点约等于多读两个字的停顿
_PAUSE_CHARS = 2.0

_NO_TEXT = "\x00"  # 缓存哨兵:确认识别过且无字;空串/缺失 = 未完成,续跑时重 OCR


def _cache_val(text: str) -> str:
    """写入缓存:空文本换成哨兵,与「未识别」区分开。"""
    return text if text else _NO_TEXT


def _cache_text(val: str) -> str:
    """读出缓存:哨兵还原为空文本。"""
    return "" if val == _NO_TEXT else val


def _ocr_cache_meta(geom: dict | None = None) -> dict:
    """OCR 缓存元数据:引擎/语言/抽帧几何变化时旧缓存整体作废。

    缓存以帧文件名为键,而帧名是抽帧序号(frame_000001.jpg),不含任何几何信息。
    只校验引擎/语言时,改了 --crop(如换成全屏 `--crop 1`)或 --fps 重跑,同一帧名
    指向画面上完全不同的区域,旧识别文本会被套到新帧上,再按它分段翻译 —— 整片
    字幕错位。故把抽帧几何(geom:crop/fps/start/end)一并纳入校验,几何变了即整批
    作废重新识别。geom 缺省表示调用方没有几何信息(续跑同一批帧),此时不参与校验。
    """
    meta = {
        "v": 3,  # v3:纳入抽帧几何;v2:空文本存 _NO_TEXT 哨兵;v1:空串是真实无字
        "provider": settings.OCR_PROVIDER,
        "language": settings.ocr_language(),
        "upscale": bool(settings.OCR_UPSCALE),
        "model": settings.OCR_MODEL,
    }
    if geom:
        meta["geom"] = geom
    return meta


def load_ocr_cache(path: Path | None, force: bool, geom: dict | None = None) -> dict:
    """读工作目录 OCR 缓存;--force 忽略;元数据(引擎/语言/抽帧几何)不符则作废。

    geom 传入时要求缓存里的几何完全一致(缺 geom 键的旧缓存也作废);不传时跳过
    几何校验,供「同一批帧续跑」这类调用方使用。
    """
    if not path or force or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError, OSError:
        return {}
    meta = data.get("__meta__") if isinstance(data, dict) else None
    want = {k: v for k, v in _ocr_cache_meta(geom).items() if k != "v"}
    got = (
        {k: v for k, v in meta.items() if k != "v"} if isinstance(meta, dict) else None
    )
    if geom is None:
        # 调用方没有几何信息(例如只用缓存里的帧名续跑):引擎/语言仍要匹配,
        # 几何键不计入比较,否则带 geom 的缓存会被一律作废
        want.pop("geom", None)
        if got is not None:
            got.pop("geom", None)
    if got != want:
        return {}  # 引擎/语言/抽帧几何变了,旧识别结果不可信
    data.pop("__meta__", None)
    if meta.get("v") not in (2, 3):
        # v1 旧缓存:空串 = 真实识别过但无字,迁移为哨兵
        data = {k: _cache_val(v) for k, v in data.items()}
    else:
        # v2/v3:空串 = 未完成占位(中断),当作不存在,续跑重 OCR
        data = {k: v for k, v in data.items() if v != ""}
    return data


def save_ocr_cache(path: Path | None, cache: dict, geom: dict | None = None) -> None:
    # 空 cache 也要落盘:几何变了而这一轮没有帧要识别时,只有写出新 __meta__
    # 才能让旧几何的缓存彻底失效,否则文件里留着旧 meta 会被下次误读
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({**cache, "__meta__": _ocr_cache_meta(geom)}, ensure_ascii=False),
        encoding="utf-8",
    )


def ocr_segments(
    req: ExtractRequest, extract_dir: Path, engine, work: Path | None = None
) -> tuple[list[segment.Segment], list[Path]]:
    """抽帧 -> 筛选 -> OCR。返回 (字幕段列表, 真正送入 OCR 的帧路径)。"""
    t0 = time.monotonic()
    paths, spans, masks, _cores, frame_dur, offset = select_keyframes(req, extract_dir)
    key_idx = [k for _, _, k in spans]
    # 无字帧靠 predict 内部跳过 rec,空文本在 build_segments 里被丢弃,无需额外检测
    # OCR 缓存:已识别过的帧序号/文本存工作目录,重跑时直接复用(--force 时忽略,全部重识别)。
    # 抽帧几何(crop/fps/start/end)一并进元数据:改了裁剪区或帧率后同序号帧的画面
    # 完全不同,必须整批作废,否则旧识别文本会被套到新帧上导致字幕错位。
    ocr_cache_path = workdir.WorkDir.at(work).ocr_cache if work else None
    geom = {
        "crop": str(req.crop),
        "fps": req.fps,
        "start": req.start,
        "end": req.end,
    }
    ocr_cache: dict[str, str] = load_ocr_cache(ocr_cache_path, req.force, geom)
    todo = [
        (masks[k].tobytes(), paths[k])
        for k in key_idx
        if paths[k].name not in ocr_cache
    ]
    if len(todo) < len(key_idx):
        print(f"OCR 缓存:复用 {len(key_idx) - len(todo)} 帧,新识别 {len(todo)} 帧")
    # OCR 前先落盘占位(空串=未完成,中断重跑会重识别),缓存随时反映当前进度
    for _, p in todo:
        ocr_cache.setdefault(p.name, "")
    save_ocr_cache(ocr_cache_path, ocr_cache, geom)

    def _flush(p: Path, text: str) -> None:
        """每识别完一帧就落盘缓存,中断重跑不用从头再识别。"""
        ocr_cache[p.name] = _cache_val(text)
        save_ocr_cache(ocr_cache_path, ocr_cache, geom)

    fresh = (
        ocr_dedup(engine, todo, on_text=_flush, progress=req.progress) if todo else []
    )
    for (mask, p), text in zip(todo, fresh):
        ocr_cache[p.name] = _cache_val(text)
    save_ocr_cache(ocr_cache_path, ocr_cache, geom)
    texts = [_cache_text(ocr_cache.get(paths[k].name, "")) for k in key_idx]
    saved = 100 * (1 - len(key_idx) / max(1, len(paths)))
    print(f"停顿触发:识别 {len(key_idx)}/{len(paths)} 帧,省 {saved:.0f}% OCR")
    utils.dbg(
        {
            "stage": "ocr",
            "evt": "texts",
            "n": len(key_idx),
            "items": [
                {"frame": paths[k].name, "idx": k, "text": t}
                for k, t in zip(key_idx, texts)
            ],
        }
    )
    timed = []
    for (s, e, _k), text in zip(spans, texts):
        for i in range(s, e + 1):
            timed.append((offset + i * frame_dur, text))
    segs = segment.build_segments(timed, frame_dur=frame_dur, threshold=req.similarity)
    ocr_paths = [paths[k] for k in key_idx]

    print(f"合并为 {len(segs)} 条字幕 (识别+合并 {time.monotonic() - t0:.1f}s)")
    utils.dbg(
        {
            "stage": "segment",
            "evt": "merged",
            "n": len(segs),
            "segs": [[round(s.start, 3), round(s.end, 3), s.text] for s in segs],
        }
    )
    return segs, ocr_paths


def vision_segments(
    req: ExtractRequest, extract_dir: Path, work: Path | None = None
) -> tuple[list[segment.Segment], list[handoff.Screen]]:
    """视觉整读工作流:抽帧 → 关键帧 → 逐帧原图按顺序读 → (字幕段, 屏结构)。

    与 ocr_segments 的产物形状一致(段 + 原文 + 译文),区别是原文和译文一次拿到,
    不再经过百度 OCR 与文本翻译。模型漏帧(没给译文)的段 tr 留空,后续翻译阶段
    会按文本路线补翻,不会留下空洞。

    第二个返回值是屏结构(`handoff.Screen`):一屏(一关键帧)一条,屏自己带该帧的
    可视区间,单个字幕是屏的子项。读图模型已把一屏拆成单句,单句段的时间只是按字数
    分摊的秒数,画面上的文字在整屏期间一直可见,打码「按整屏算时间」要的就是屏区间;
    写进 `.jpsub/screens.json`。
    """
    from . import vision as _vision

    t_start = time.monotonic()
    quiet = req.quiet
    paths, spans, _masks, _cores, frame_dur, offset = select_keyframes(
        req, extract_dir, quiet
    )
    key_idx = [k for _, _, k in spans]
    key_paths = [paths[k] for k in key_idx]
    wd = workdir.WorkDir.at(work) if work else None
    cfg = req.cfg or ai.resolve_config(
        api_base=req.api_base, api_key=req.api_key, model=req.model
    )
    if not cfg.get("model"):
        raise SystemExit(
            "错误:视觉整读需要视觉模型,请在 .env 设置 MODEL(或 --model);"
            "本次想走百度 OCR 就加 --no-vision,或把 .env 的 WORKFLOW 设为 ocr"
        )
    # 抽帧几何与模型都进缓存元数据:改了 crop/fps/start/end 或换了模型,旧结果整批作废
    geom = {"crop": str(req.crop), "fps": req.fps, "start": req.start, "end": req.end}
    meta = _vision.cache_meta(cfg, geom)
    cache_path = wd.vision_cache if wd else None
    cache = _vision.load_cache(cache_path, req.force, meta)
    todo = [p for p in key_paths if p.name not in cache]
    if len(todo) < len(key_paths):
        print(f"视觉整读缓存:复用 {len(key_paths) - len(todo)} 帧,新读 {len(todo)} 帧")
    # 不预写占位:缓存里「存在且为空」= 读过且确认无字幕,预写会让中断后的帧被当成无字帧跳过

    def _flush(batch: dict[int, list[tuple[str, str]]]) -> None:
        """每批读完就落盘,中断不用从头再读(键是 todo 的下标)。"""
        for i, pairs in batch.items():
            if 0 <= i < len(todo):
                cache[todo[i].name] = [[src, tr] for src, tr in pairs]
        _vision.save_cache(cache_path, cache, meta)

    if todo:
        comment = None
        if wd is not None and wd.comment.exists():
            comment = wd.comment.read_text(encoding="utf-8").strip() or None
        glossary = load_glossary(work, req.glossary) if work else {}
        if glossary and not quiet:
            print(f"名词对照表:{len(glossary)} 条(整表交给视觉模型)")
        tags = wd.tags() if wd is not None else ""
        got = _vision.read_translate(
            todo,
            cfg,
            comment=comment,
            glossary=glossary or None,
            prompt_file=req.prompt_file,
            tags=tags or None,
            long=long_mode(req, tags, quiet),
            quiet=quiet,
            on_batch=_flush,
        )
        for i, frame_pairs in got.items():
            if 0 <= i < len(todo):
                cache[todo[i].name] = [[src, tr] for src, tr in frame_pairs]
        _vision.save_cache(cache_path, cache, meta)
        miss = [p for p in todo if p.name not in cache]
        if miss and not quiet:
            # 块数与图片数对不上且拆到单帧仍对不上:这些帧没有原文,重跑会只补这几帧
            print(f"  视觉整读:{len(miss)} 帧没读出来(模型块数对不上),重跑只会补这几帧")

    # 逐帧句对 → 屏:拆单句由读图模型完成(一屏多句就是块内多组「原:/译:」),
    # 这里只按停顿触发的关键帧区间给每句分时间;同句在相邻关键帧持续出现时合并成段。
    # 同一页可能被关键帧筛选切成相邻两段(画面淡出等),两段读出的原文逐句相同时
    # 并入前一屏并把屏区间延到后一段末尾,不重复建屏。
    pages: list[tuple[float, float, list[tuple[str, str]]]] = []
    for s, e, k in spans:
        items = [
            (txt, tr)
            for src, tr in (cache.get(paths[k].name) or [])
            if (txt := segment.normalize(src))
        ]
        if not items:
            continue
        f0 = offset + s * frame_dur
        f1 = offset + (e + 1) * frame_dur
        if (
            pages
            and f0 <= pages[-1][1] + 1e-6
            and [txt for txt, _ in items] == [txt for txt, _ in pages[-1][2]]
        ):
            p0, p1, prev = pages[-1]
            pages[-1] = (
                p0,
                max(p1, f1),
                [(txt, tr or old_tr) for (txt, tr), (_, old_tr) in zip(items, prev)],
            )
            continue
        pages.append((f0, f1, items))
    segs: list[segment.Segment] = []
    screens: list[handoff.Screen] = []
    for f0, f1, items in pages:
        durs = _distribute_dur([txt for txt, _ in items], f0, f1)
        cur_t = f0
        for i, ((txt, tr), dur) in enumerate(zip(items, durs)):
            end = f1 if i == len(items) - 1 else min(cur_t + dur, f1)
            segs.append(segment.Segment(cur_t, end, txt, tr=tr or None))
            cur_t = end
        # 屏先只记关键帧区间(整屏期间文字一直可见),子项等跨帧合并后再回填
        screens.append(handoff.Screen(f0, f1, [], text=None))
    merged: list[segment.Segment] = []
    for seg in segs:
        if (
            merged
            and seg.text == merged[-1].text
            and seg.start <= merged[-1].end + frame_dur * 1.5
        ):
            merged[-1].end = max(merged[-1].end, seg.end)
            if not merged[-1].tr:
                merged[-1].tr = seg.tr
            continue
        merged.append(seg)
    segs = merged
    screens = handoff.regroup(screens, segs)  # 合并后的单句段按重叠回填各屏子项
    # 译文同时写进翻译缓存:渲染/调整器/续翻都认这一份,重跑也免重读
    if wd is not None:
        trc = TranslationCache(wd.cache)
        for x in segs:
            if x.text and x.tr and not handoff.is_bad_tr(x.tr, x.text):
                trc.put(x.text, x.tr)
        trc.save()
    n_tr = sum(1 for x in segs if x.tr)
    saved = 100 * (1 - len(key_idx) / max(1, len(paths)))
    print(
        f"视觉整读:读 {len(key_idx)}/{len(paths)} 帧(省 {saved:.0f}% 抽帧),"
        f"合并为 {len(segs)} 条字幕,{n_tr} 条自带译文"
        f" (用时 {time.monotonic() - t_start:.1f}s)"
    )
    utils.dbg(
        {
            "stage": "vision",
            "evt": "segments",
            "n": len(segs),
            "segs": [[round(x.start, 3), round(x.end, 3), x.text, x.tr] for x in segs],
        }
    )
    return segs, screens


def ocr_batch_stage(
    engine,
    work: Path,
    *,
    force: bool = False,
    similarity: float | None = None,
    cache: Path | None = None,
    quiet: bool = False,
    progress=None,
) -> Path:
    """批量模式阶段B:读取 _batch 元数据,OCR 关键帧,产出 screens.json。

    quiet=True 时不打印中间统计(缓存/去重/合并),由调用方统一展示。
    """

    def _say(msg: str):
        if not quiet:
            print(msg)

    bdir = workdir.WorkDir.at(work).hidden / "_batch"
    meta = json.loads((bdir / "meta.json").read_text(encoding="utf-8"))
    fps = meta["fps"]
    offset = meta["offset"]
    spans = [tuple(s) for s in meta["spans"]]
    frame_dur = 1.0 / fps
    frames_ = [bdir / f for f in meta["frames"]]
    hashes = meta["hashes"]

    ocr_cache_path = workdir.WorkDir.at(work).ocr_cache
    # 阶段A 已把本批帧固化在 _batch/ 下,帧名固定对应这批画面;抽帧几何取自同批
    # meta(阶段A 写),batch 换过裁剪区/帧率时几何变化即整批作废重识别
    geom = {"crop": meta.get("crop"), "fps": fps, "start": meta.get("start")}
    ocr_cache: dict[str, str] = load_ocr_cache(ocr_cache_path, force, geom)
    todo = [(h, p) for h, p in zip(hashes, frames_) if p.name not in ocr_cache]
    if len(todo) < len(frames_):
        _say(f"OCR 缓存:复用 {len(frames_) - len(todo)} 帧,新识别 {len(todo)} 帧")
    # OCR 前先落盘占位(空串=未完成,中断重跑会重识别),缓存随时反映当前进度
    for _, p in todo:
        ocr_cache.setdefault(p.name, "")
    save_ocr_cache(ocr_cache_path, ocr_cache, geom)
    # 按掩膜哈希去重:同一画面只识别一次
    uniq: dict[str, Path] = {}
    for h, p in todo:
        uniq.setdefault(h, p)
    # 逐帧识别,批量模式经 progress 上报实时进度;每帧落盘缓存防中断重跑
    uniq_paths = list(uniq.values())
    fresh: list[str] = []
    for i, p in enumerate(uniq_paths):
        fresh.append(_ocr_one(engine, p))
        ocr_cache[p.name] = _cache_val(fresh[-1])
        save_ocr_cache(ocr_cache_path, ocr_cache, geom)
        if progress:
            progress(i + 1, len(uniq_paths))
    saved = len(todo) - len(uniq)
    if saved:
        _say(f"重复画面去重:识别 {len(uniq)}/{len(todo)} 帧,省 {saved} 次 OCR")
    text_of = dict(zip(uniq.keys(), fresh))
    for h, p in todo:
        ocr_cache[p.name] = _cache_val(text_of[h])
    save_ocr_cache(ocr_cache_path, ocr_cache, geom)
    texts = [_cache_text(ocr_cache.get(p.name, "")) for p in frames_]

    timed = []
    for (s, e, _k), text in zip(spans, texts):
        for i in range(s, e + 1):
            timed.append((offset + i * frame_dur, text))
    segs = segment.build_segments(
        timed,
        frame_dur=frame_dur,
        threshold=settings.SIMILARITY if similarity is None else similarity,
    )
    _say(f"合并为 {len(segs)} 条字幕")
    work = save_work(
        ExtractRequest(
            video=work,
            work=work,
            cache=cache,
            quiet=quiet,
        ),
        segs,
        work,
        fresh=True,
    )
    shutil.rmtree(bdir, ignore_errors=True)
    return work


# ---- 段落落盘 ----


def _align_voice_screens(
    screens: list[handoff.Screen],
    video: Path | None,
    work: Path,
    *,
    quiet: bool = False,
) -> dict | None:
    """工作流收尾:按视频音轨把各屏子项时间对齐到语音(无音轨跳过,不改文本)。"""
    wd = workdir.WorkDir.at(work)
    v = Path(video) if video and Path(video).is_file() else wd.video()
    stats = voice.align_screens_to_video(
        screens, v, quiet=quiet, cache_path=wd.voice_rms
    )
    if stats is not None:
        utils.dbg(
            {
                "stage": "align",
                "evt": "done",
                "work": str(work),
                "video": str(v) if v else None,
                **stats,
            }
        )
    return stats


def save_work(
    req: ExtractRequest,
    segs: list[segment.Segment],
    work: Path,
    *,
    fresh: bool = False,
    screens: list[handoff.Screen] | None = None,
) -> Path:
    """把 OCR 段落写进工作目录(单视频与批量模式共用):

    - 覆盖前自动备份 screens.json 到 `.jpsub/backup/`;
    - `screens is None` 按 OCR 链路建屏(`handoff.wrap_segments`:每段一屏、
      text=段原文),视觉整读传它的屏结构(无 text);
    - 新识别(fresh=True)时按视频音轨对齐各屏子项时间(无音轨跳过);
    - 已有识别结果里同键或对齐前同键同原文的段保留旧 tr(重跑免重翻)。

    结构与还原口径见 docs/learn/01-工作目录与权威数据.md。
    """
    wd = workdir.WorkDir.at(work)
    cache = TranslationCache(req.cache or wd.cache)
    seg_file = wd.screens
    try:
        old_screens = handoff.read_screens(seg_file)  # 旧目录在读时迁移
    except FileNotFoundError:
        old_screens = None
    out_screens = screens if screens is not None else handoff.wrap_segments(segs)
    flat_out = handoff.flatten(out_screens)
    raw_keys = [f"{s.start:.2f}-{s.end:.2f}" for s in flat_out]
    if fresh:
        _align_voice_screens(out_screens, req.video, work, quiet=req.quiet)
    if old_screens is not None:
        # 已有识别结果:同键或对齐前同键且同原文的段保留旧 tr 快照(重跑免重翻;
        # --force 时由 translate 的 force 全量覆盖,这里保留只为 extract --notrans 不丢译文)
        # 键用纯秒数表示(0.01s 精度),旧军方时间键体系已废弃
        old = {f"{s.start:.2f}-{s.end:.2f}": s for s in handoff.flatten(old_screens)}
        for i, s in enumerate(flat_out):
            # 先试对齐后键,再试对齐前键;新键存在但原文已变时不能挡住旧键回退
            for key in (f"{s.start:.2f}-{s.end:.2f}", raw_keys[i]):
                o = old.get(key)
                if o and o.text == s.text and not handoff.is_untranslated(o.tr or ""):
                    s.tr = o.tr
                    break
    wd.backup(seg_file)  # 覆盖前备份
    handoff.write_screens(out_screens, seg_file)
    if not req.quiet:
        print(f"工作目录:{work}")
        todo = handoff.pending_texts(segs, cache)
        print(f"待翻译 {len(todo)} 句(共 {len(segs)} 段)")
        if todo:
            print("默认将自动调用 AI 翻译;加 --notrans 可停在此步")
    return work


# ---- 名词对照表 / 长文翻译 ----


def load_glossary(work: Path, extra: Path | None = None) -> dict[str, str]:
    """加载名词对照表:程序根 glossary.txt + 工作目录 glossary.txt + settings 指定文件,
    extra 指定的文件优先级最高(后加载覆盖同名词条)。"""
    paths = [settings.program_root() / "glossary.txt", Path(work) / "glossary.txt"]
    cfg_file = settings.GLOSSARY_FILE
    if cfg_file:
        paths.append(Path(cfg_file).expanduser())
    if extra:
        paths.append(Path(extra))
    return utils.read_glossary(paths)


def long_translate(
    items: list[tuple[str, str]],
    cfg: dict,
    *,
    comment: str | None = None,
    glossary: dict[str, str] | None = None,
    quiet: bool = False,
    cache: TranslationCache | None = None,
    use_cache: bool = True,
    on_item=None,
    src_lang: str | None = None,
    to_lang: str | None = None,
    prompt_file: str | None = None,
    tags: str | None = None,
    fail_log: str | None = None,
) -> dict[str, str]:
    """长文模式(--long):每条原文按「。」拆成单句,逐句单独翻译后按原序拼回。

    单句失败只丢那一句(以 [[原句]] 占位),不会毁掉整条;拆出的重复句子只翻一次。
    整条一句都没译成(含无句末标点、拆不出句的原文)时整条记 [[原句]],不把
    空串当译文写回 segments——否则 expand_long_segments 的保留整条分支会因
    tr 为空把原文当成译文。cache 传入时单句译文进缓存(use_cache=False 时不读缓存,
    也就是「重翻」必须整条重新翻译,不能拿旧单句译文凑);
    on_item(key, 合并译文) 在每条原文的全部句子翻完后回调,供调用方实时写回。
    """
    split_of: list[list[str]] = []
    sents: list[str] = []
    seen: set[str] = set()
    for _k, t in items:
        # 拆句:见 handoff.split_sents(引号感知,闭引号后必拆)
        parts = handoff.merge_short_sents(handoff.split_sents(t))
        split_of.append(parts)
        for p in parts:
            if p not in seen:
                seen.add(p)
                sents.append(p)
    # 单句先查缓存,命中直接用,只把没缓存的发给 AI(重翻 use_cache=False:全部重来)
    got: dict[str, str] = {}
    todo: list[tuple[str, str]] = []
    for s in sents:
        v = cache.get(s) if (cache and use_cache) else None
        if v and not handoff.is_untranslated(v):
            got[s] = v
        else:
            todo.append((s, s))
    if not quiet:
        n_cached = len(sents) - len(todo)
        msg = f"长文模式:{len(items)} 条原文拆成 {len(sents)} 个单句(去重后),并发翻译"
        if n_cached:
            msg += f"(缓存命中 {n_cached} 句)"
        print(msg)

    def _on_batch(d: dict) -> None:
        for k, v in d.items():
            got[k] = v
            if cache is not None and v and not handoff.is_bad_tr(v, k):
                cache.put(k, v)  # 单句译文也进缓存,下次长文模式直用

    if todo:
        ai.translate_texts_parallel(
            todo,
            cfg,
            concurrency=ai.calc_concurrency(todo),
            comment=comment,
            glossary=glossary,
            quiet=quiet,
            on_batch=_on_batch,
            refuse_fix=False,  # 拒译句不补问省 token,标记后由续翻重试
            fail_log=fail_log,
            src_lang=src_lang,
            to_lang=to_lang,
            prompt_file=prompt_file,
            tags=tags,
        )
    out: dict[str, str] = {}
    for (k, _t), parts in zip(items, split_of):
        buf = []
        miss: list[str] = []
        for p in parts:
            tr = got.get(p, "")
            if tr and not handoff.is_bad_tr(tr, p):
                buf.append(tr)
            else:
                miss.append(p)  # 先记缺失:整条无有效句时退回原文
                buf.append(handoff.orig_mark(p))  # 单句失败:[[原句]] 占位,续翻只补这句
        merged = "".join(buf)
        if len(miss) == len(parts):
            merged = handoff.orig_mark(k)  # 整条一句没译成:占位,续翻整条重试
        out[k] = merged
        if on_item:
            on_item(k, merged)
    return out


def _distribute_dur(parts: list[str], t0: float, t1: float) -> list[float]:
    """把 [t0,t1] 按时长权重分给各句,保证每句至少 settings.MIN_SENT_DUR。

    权重 = 字数 + 句末标点停顿:整条台词里句与句之间的停顿是真实存在的,
    只按字数分配会让「短句+长停顿」的场景(如「えっ。」「……そうか。」)
    短句一闪而过。句末标点(。!?!…)追加 _PAUSE_CHARS 个字的等价权重。

    短句兜底:按比例算出来不足 MIN_SENT_DUR 的句按 MIN_SENT_DUR 计,超出总时长
    时整体等比压缩(此时全部句都短,只能一起缩,不再保证下限)。返回值总和
    恒等于 t1-t0。
    """
    span = t1 - t0
    if span <= 0 or not parts:
        return [0.0] * len(parts)
    weights = [
        len(p) + (_PAUSE_CHARS if p and p[-1] in handoff.SENT_END else 0.0)
        for p in parts
    ]
    total = sum(weights) or 1.0
    durs = [span * w / total for w in weights]
    floor = settings.MIN_SENT_DUR
    if floor > 0:
        durs = [max(floor, d) for d in durs]
        k = span / sum(durs)  # 补足下限后总和会变大,等比拉回原区间
        durs = [d * k for d in durs]
    return durs


def expand_long_segments(
    segs: list[segment.Segment], cache: TranslationCache | None
) -> tuple[list[segment.Segment], int]:
    """长文模式收尾:把拆句翻译的段展开成单句段(每句一个 Segment)。

    时间按句长比例分配;每句译文取单句缓存,缺失句以[[原句]]占位。
    某段若拆出的句子缺缓存、而整条译文又不是未译占位(旧普通模式产物,
    无法对应到句),保持整条不拆。返回(新段列表, 展开的段数)。"""
    out: list[segment.Segment] = []
    n = 0
    for s in segs:
        parts = handoff.split_sents(s.text) if s.text else []
        parts = handoff.merge_short_sents(parts)
        if len(parts) <= 1:
            out.append(s)
            continue
        trs = [cache.get(p) if cache else None for p in parts]
        missing = [p for p, tr in zip(parts, trs) if not tr or handoff.is_bad_tr(tr, p)]
        merged_bad = bool(s.tr) and handoff.is_bad_tr(s.tr, s.text)
        if missing and not merged_bad:
            out.append(s)  # 对应不到句,保持整条
            continue
        durs = _distribute_dur(parts, s.start, s.end)
        prev = cur = s.start
        for k, (p, tr, dur) in enumerate(zip(parts, trs, durs)):
            # 只用未取整的累加值,末句强制对齐 s.end:逐句 round 到毫秒会在
            # 极短段(总长几毫秒)把末尾几句压平成 0 时长,渲染出空字幕条目
            cur = s.end if k == len(parts) - 1 else min(cur + dur, s.end)
            out.append(
                segment.Segment(
                    prev,
                    cur,
                    p,
                    tr=tr
                    if tr and not handoff.is_bad_tr(tr, p)
                    else handoff.orig_mark(p),
                )
            )
            prev = cur
        n += 1
    return out, n


def has_pending(work: Path) -> bool:
    """screens.json 里是否有未翻译的句子(没有识别结果视为无待翻)。"""
    wd = workdir.WorkDir.at(work)
    try:
        segs = handoff.read_segments(wd.screens)
    except FileNotFoundError:
        return False
    cache = TranslationCache(wd.cache)
    return bool(handoff.pending_texts(segs, cache))


def _needs_long_collapse(work: Path) -> bool:
    """显式 --no-long 时:有没有带整屏原文的屏仍是拆句形态(需塌回整条)。

    `translate` 的 long=False 分支会做这个塌回;`run`/`download`/`extract` 走
    `finish` 时若只看 has_pending,已译的长文产物不会被塌回,与 translate 子命令
    不一致(长文产物子项都有译文,has_pending 为假)。视觉整读屏没有 text,不算。
    """
    wd = workdir.WorkDir.at(work)
    try:
        screens = handoff.read_screens(wd.screens)
    except FileNotFoundError:
        return False
    return any(
        sc.text and not (len(sc.segments) == 1 and sc.segments[0].text == sc.text)
        for sc in screens
    )


# ---- 烧录 ----


def burn(video: Path, ass_file: Path) -> Path:
    """用 ffmpeg 把 ASS 字幕烧录进视频,输出工作目录内 <视频名>.burned.mp4。"""
    import subprocess

    out = workdir.WorkDir.of(video).product(video, ".burned.mp4")
    # filter 级双重转义(filtergraph 层 + 选项层):反斜杠、引号、分隔符都要转
    escaped = str(ass_file)
    for _ in range(2):
        for ch, rep in (
            ("\\", "\\\\"),
            ("'", "\\'"),
            (":", "\\:"),
            (",", "\\,"),
            (";", "\\;"),
            ("[", "\\["),
            ("]", "\\]"),
        ):
            escaped = escaped.replace(ch, rep)
    cmd = [
        settings.binary("ffmpeg"),
        "-y",
        "-threads",
        str(settings.ffmpeg_threads()),
        "-i",
        str(video),
        "-vf",
        f"subtitles={escaped}",
        "-c:a",
        "copy",
        str(out),
    ]
    print(f"烧录字幕:{video} -> {out}")
    subprocess.run(cmd, check=True)
    print(f"完成:{out}")
    return out


# ---- 阶段入口 ----


def is_full_frame_crop(crop: str) -> bool:
    """是否 crop 1 全屏裁剪(--crop 1 被 cli 展开成 CROP_PRESETS["1"])。

    只在全屏裁剪下启用低字数帧过滤:底部裁剪的掩膜像素尺度与全屏不同
    (面积约 1/4.7 但文字密度更高),绝对字数阈值跨 crop 不成立。
    """
    full = (settings.CROP_PRESETS or {}).get("1")
    return bool(full) and crop == full


# 低字数阈值占掩膜面积的比例。掩膜固定缩到 frames.DIFF_SIZE(默认 256×64),
# 尺寸不随抽帧分辨率变化,故绝对阈值 800px 本就等价于固定比例;写成比例是
# 为 DIFF_SIZE 将来变化时自适应。实测正文 ≥800px、标题/淡入 <784px。
LOW_TEXT_RATIO = 800 / (frames.DIFF_SIZE[0] * frames.DIFF_SIZE[1])


def filter_low_text_spans(
    spans: list[tuple[int, int, int]],
    masks: list,
) -> list[tuple[int, int, int]]:
    """crop 1 下滤掉标题/空镜/淡入帧:段 key 掩膜像素低于阈值时,
    段内有够字的帧就把 key 重选到该帧(不丢正文),否则整段不产出。
    阈值按掩膜面积计算(LOW_TEXT_RATIO × 掩膜面积);掩膜尺寸固定,
    等价于固定字数阈值,只比字数多少、不比邻居,避免误杀。"""
    if not masks:
        return spans
    px = [sum(m.histogram()[1:]) for m in masks]
    threshold = masks[0].width * masks[0].height * LOW_TEXT_RATIO
    out: list[tuple[int, int, int]] = []
    for s, e, k in spans:
        if px[k] >= threshold:
            out.append((s, e, k))
            continue
        seg = px[s : e + 1]
        best = max(seg)
        if best >= threshold:
            out.append((s, e, s + seg.index(best)))  # 段内有正文,重选 key
        # 否则整段跳过(纯标题/空镜/淡入,无正文)
    return out


def extract(req: ExtractRequest) -> Path:
    """抽帧 → 筛选 → OCR/视觉整读,产出工作目录内的 screens.json;预览模式只留帧。"""
    work = Path(req.work) if req.work else workdir.WorkDir.of(req.video).root
    work.mkdir(parents=True, exist_ok=True)
    # --extract-only 或 --selected-only 任一出现:只抽帧不 OCR,并保留截图
    preview = req.preview or req.selected_only
    keep = work  # 预览模式下帧保存到工作目录
    extract_dir = Path(tempfile.mkdtemp(prefix="jpsub_"))
    # OCR/筛选中途失败时沿用已有 screens.json,不能把上一次的陈旧结果当成本次识别写回
    seg_file = workdir.WorkDir.at(work).screens
    reused = False  # segs 是否沿用已有 screens.json(而非本次识别),决定失败提示
    screens: list[handoff.Screen] | None = None  # 视觉整读的屏结构,写 screens.json
    try:
        if preview:
            all_frames = frames.extract_frames(
                req.video,
                extract_dir,
                fps=req.fps,
                crop=req.crop,
                start=req.start,
                end=req.end,
            )
            print(f"抽到 {len(all_frames)} 帧 (仅抽帧不 OCR)")
            if req.selected_only:
                # 统一用停顿触发筛选:只保留每段打字完成后的静止末帧
                masks, cores = frames.text_core_masks(all_frames)
                masks, cores = frames.strip_static(masks), frames.strip_static(cores)
                diffs = trigger.mask_diffs(masks)
                # settle_frames+1:停顿必须"超过"阈值才收尾,恰好等于阈值的
                # 短停顿也会走合并逻辑,避免打字中途同长度停顿切出多余关键帧
                spans = trigger.select_keyframes(
                    diffs,
                    change_threshold=req.diff_threshold,
                    settle_frames=req.settle_frames + 1,
                    max_run=req.max_run,
                    merge_short_pauses=True,
                    masks=masks,
                    cores=cores,
                )
                if is_full_frame_crop(req.crop):
                    before = len(spans)
                    spans = filter_low_text_spans(spans, masks)
                    if len(spans) != before:
                        print(f"crop 1 低字数帧过滤: {before} -> {len(spans)} 段")
                saved_frames = [all_frames[sp[2]] for sp in spans]
                print(f"筛选出 {len(saved_frames)}/{len(all_frames)} 帧")
            else:
                saved_frames = all_frames
            keep.mkdir(parents=True, exist_ok=True)
            for stale in list(keep.glob("frame_*.jpg")) + list(
                keep.glob("frame_*.webp")
            ):
                stale.unlink()
            for fp in saved_frames:
                shutil.copy2(fp, keep / fp.name)
            print(f"保留 {len(saved_frames)} 帧 -> {keep}")
        else:
            if not req.force:
                # 已有识别结果(含只有旧 segments.json 的目录,读时自动迁移):
                # 跳过抽帧/OCR,原样沿用屏结构(--force 可强制重跑)
                try:
                    screens = handoff.read_screens(seg_file)
                except FileNotFoundError:
                    screens = None
                if screens is not None:
                    print(f"已有 {seg_file},跳过 OCR(--force 可强制重跑)")
                    segs = handoff.flatten(screens)
                    reused = True
                    return save_work(req, segs, work, fresh=False, screens=screens)
            if req.vision:
                _, screens = vision_segments(req, extract_dir, work)
                segs = handoff.flatten(screens)  # 段即屏子项的引用
            else:
                engine = req.engine or make_engine()
                segs, _ = ocr_segments(req, extract_dir, engine, work=work)
    except Exception:
        if seg_file.exists() and not reused:
            print(f"本次识别失败,保留已有 {seg_file}(未改动);可用 --force 重跑")
        raise
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)

    if preview:
        print(f"仅抽帧完成 -> {keep}")
        return work

    return save_work(req, segs, work, fresh=True, screens=screens)


def _work_of(work: Path | None, video: Path | None) -> Path:
    """工作目录缺省时按视频推断(主页「翻译(run)」只带视频路径,work/video 都可能为空)。"""
    if work:
        return Path(work)
    if video:
        return workdir.WorkDir.of(video).root
    raise SystemExit("错误:缺少工作目录,先运行 extract")


def long_mode(
    req: ExtractRequest | TranslateRequest, tags: str, quiet: bool = False
) -> bool:
    """长文三态判定:显式 req.long(UI 勾选/--long/--no-long)优先,未指定才按 TAG_LONG 标签自动启用。

    翻译与视觉整读共用:视觉整读按它选每批图数(非长文一屏一句,批可以大)。
    """
    flag = req.long
    if flag is None:
        hit = next((k for k in settings.TAG_LONG or () if k in tags), None)
        flag = hit is not None
        if hit and not quiet:
            print(f"标签命中 {hit},自动启用长文模式")
    return bool(flag)


def translate(req: TranslateRequest) -> Path:
    """翻译工作目录里的 screens.json:待翻句子发给 AI,译文写回段的 tr 并落盘。"""
    quiet = req.quiet
    work = _work_of(req.work, req.video)
    wd = workdir.WorkDir.at(work)
    seg_file = wd.screens
    try:
        screens = handoff.read_screens(seg_file)
    except FileNotFoundError:
        raise SystemExit(f"错误:找不到 {seg_file},先运行 extract") from None
    cache = TranslationCache(req.cache or wd.cache)
    segs = handoff.flatten(screens)  # 屏子项的引用:改 tr 即改屏内子项
    # 显式关掉长文(网页取消勾选「长文」/--no-long):拆没拆句由屏结构判断,
    # 带整屏原文的屏(OCR 链路)换回整条再翻;视觉整读屏无 text,模型拆好的单句保持原样
    if req.long is False:
        changed = False
        for sc in screens:
            if not sc.text:
                continue
            if len(sc.segments) == 1 and sc.segments[0].text == sc.text:
                continue
            sc.segments = [segment.Segment(sc.start, sc.end, sc.text)]
            changed = True
        if changed:
            wd.backup(seg_file)  # 换段落结构前备份
            _align_voice_screens(screens, req.video, work, quiet=quiet)
            handoff.write_screens(screens, seg_file)
            segs = handoff.flatten(screens)
            if not quiet:
                print(f"关闭长文:段落已回到整条原文({len(segs)} 条)")

    def _expand_and_write() -> None:
        """长文模式收尾:把拆句翻译的段展开成单句段并落盘(已展开则为空操作)。

        只展开带整屏原文(屏 text)的 OCR 屏;视觉整读屏的子项就是 screens.json
        的字幕,长文模式也直接用子项,不本地拆句改写屏结构。"""
        ocr = [sc for sc in screens if sc.text]
        if not ocr:
            return
        new, n = expand_long_segments(handoff.flatten(ocr), cache)
        if not n:
            return
        new_screens = [sc for sc in screens if not sc.text] + handoff.regroup(ocr, new)
        new_screens.sort(key=lambda sc: sc.start)
        _align_voice_screens(new_screens, req.video, work, quiet=quiet)
        wd.backup(seg_file)  # 展开结构会覆盖 screens.json,先备份
        handoff.write_screens(new_screens, seg_file)
        screens[:] = new_screens
        segs[:] = handoff.flatten(new_screens)
        cache.save()
        if not quiet:
            print(f"长文拆句:{n} 条已展开为单句段")

    if req.force:
        wd.backup(seg_file)  # 重翻会覆盖全部译文,先备份
        texts = list(dict.fromkeys(s.text for s in segs if s.text))
    else:
        # 段上缺译文但缓存有的(如手工删了 tr):直接回填,不当作待翻重花钱
        backfilled = 0
        for s in segs:
            if s.text and not (s.tr and not handoff.is_bad_tr(s.tr)):
                v = cache.get(s.text)
                if v and not handoff.is_bad_tr(v, s.text):
                    s.tr = v
                    backfilled += 1
        if backfilled and not quiet:
            print(f"从缓存回填 {backfilled} 条缺失译文")
        texts = handoff.pending_texts(segs, cache)
    if not texts:
        if backfilled:
            wd.backup(seg_file)
            handoff.write_screens(screens, seg_file)
        if not quiet:
            print("没有待翻译的句子(全部已译,--force 可强制重翻)")
        # 拆没拆句看屏结构:显式 --long 时旧产物若仍是整条屏,这里补展开成单句段;
        # 标签自动启用不替用户改动文件
        if req.long:
            _expand_and_write()
        return seg_file
    tags = wd.tags()  # 原视频标签:随 system 一次性发给 AI 供参考题材风格
    # 长文三态:显式 True/False 优先,未指定才按 TAG_LONG 标签自动启用(见 long_mode)
    long_flag = long_mode(req, tags, quiet)
    items = [(t, t) for t in texts]  # 键即原文,译文按原文回填各段
    wd.backup(seg_file)  # 翻译结果会写回 screens.json,先备份
    cfg = req.cfg or ai.resolve_config(
        api_base=req.api_base,
        api_key=req.api_key,
        model=req.model,
    )
    comment = req.comment  # 命令行/请求显式指定优先,其次工作目录 comment.txt
    if comment is None and wd.comment.exists():
        comment = wd.comment.read_text(encoding="utf-8").strip() or None
    if tags and not quiet:
        print(f"视频标签:{tags}")
    glossary = load_glossary(work, req.glossary)
    if glossary and not quiet:
        print(f"名词对照表:{len(glossary)} 条")
    src_lang = req.src_lang
    to_lang = req.to_lang
    prompt_file = req.prompt_file
    if (src_lang or to_lang) and not quiet:
        print(
            f"语言:{settings.lang_name(src_lang) if src_lang else settings.source_lang_name()}"
            f" → {to_lang or settings.TARGET_LANG}"
        )

    acc: dict[str, str] = {}  # 每批累积的部分结果:中断时保留已完成部分

    def _persist() -> None:
        """把累积译文写回 segments(含 [[原句]] 占位)与缓存并落盘。"""
        n = 0
        for s in segs:
            tr = acc.get(s.text)
            if tr is None:
                continue
            s.tr = tr  # 含占位:调整器里橙色显示,可重翻
            if not handoff.is_bad_tr(tr, s.text):
                cache.put(s.text, tr)
                n += 1
        cache.save()  # 长文模式的单句缓存也在此落盘(中断续翻的关键)
        if acc:
            _align_voice_screens(screens, req.video, work, quiet=quiet)
            handoff.write_segments(segs, seg_file)
        if n and not quiet:
            print(f"译文已写回 {seg_file}(新翻译 {n} 句)")

    def _run(bs: int, todo: list[tuple[str, str]]):
        # 普通翻译也走并发对话:实测比单对话更省 token(历史不滚雪球)且更快。
        # bs 必须透传成 group_batch:否则 --batch-size / settings.BATCH_SIZE
        # 对翻译完全无效(一直用 ai 的默认 20 句一批)
        return ai.translate_texts_parallel(
            todo,
            cfg,
            concurrency=ai.calc_concurrency(todo),
            group_batch=max(1, bs),
            comment=comment,
            glossary=glossary or None,
            progress=req.progress,
            quiet=quiet,
            on_batch=acc.update,
            fail_log=str(work / "translate-fails.txt"),
            src_lang=src_lang,
            to_lang=to_lang,
            prompt_file=prompt_file,
            tags=tags or None,
        )

    if long_flag:
        # 长文模式:整条按「。」拆句逐句翻译,单句问题不连累整条;
        # 每翻完一条就把合并译文写回 segments 并落盘,中断不丢已完成部分
        def _on_item(k: str, merged: str) -> None:
            # 含 [[原句]] 占位(该条有失败句)也写回 segments,替换掉旧的脏译文;
            # 只是整条不进缓存,下次续翻只重翻失败的单句
            for s in segs:
                if s.text == k:
                    s.tr = merged
            if not handoff.is_bad_tr(merged, k):
                cache.put(k, merged)
            cache.save()
            handoff.write_segments(segs, seg_file)

        try:
            long_translate(
                items,
                cfg,
                comment=comment,
                glossary=glossary or None,
                quiet=quiet,
                cache=cache,
                use_cache=not req.force,
                on_item=_on_item,
                src_lang=src_lang,
                to_lang=to_lang,
                prompt_file=prompt_file,
                tags=tags or None,
                fail_log=str(work / "translate-fails.txt"),
            )
        except RuntimeError as e:
            if "额度不足" in str(e):
                _expand_and_write()  # 已翻译的单句都在缓存里,先展开落盘
                _persist()  # 已翻译部分先落盘,充值后可续翻
                raise SystemExit(
                    f"\n提醒:{e}(已翻译部分已写回 segments,可充值后续翻)"
                ) from None
            raise
        _expand_and_write()  # long 产物直接保存拆句版本
        _persist()
        return seg_file

    try:
        _run(req.batch_size, items)
    except ai.CensoredError as e:
        # 单句敏感会连累整批:停止本轮,改用逐句重跑(已译部分自动跳过)
        if not quiet:
            print(f"\n内容审查拦截:{e}\n改用 batch_size=1 逐句重跑...")
        _persist()
        acc.clear()
        # 逐句重跑全部待翻句(已译部分已随 _persist 落盘,未落盘的重发)
        _run(1, items)
    except RuntimeError as e:
        if "额度不足" in str(e):
            _persist()  # 已翻译部分先落盘,充值后可续翻
            raise SystemExit(
                f"\n提醒:{e}(已翻译部分已写回 segments,可充值后续翻)"
            ) from None
        raise
    _persist()
    return seg_file


def render(req: RenderRequest) -> Path:
    """用 screens.json + 缓存生成 ASS(或 BCC);完全没有译文时用日文原文。"""
    t0 = time.monotonic()
    work = Path(req.work)
    wd = workdir.WorkDir.at(work)
    seg_file = wd.screens
    cache = TranslationCache(req.cache or wd.cache)
    segs = handoff.read_segments(seg_file)  # = flatten(screens),旧目录在此一次性迁移
    out = Path(req.output) if req.output else wd.ass
    if req.bcc:
        out = out.with_suffix(".bcc")
    trs = handoff.resolve(segs, cache)
    if not any(trs):
        # 完全没有译文:用日文原文生成字幕
        if not req.quiet:
            print("没有译文,改用日文原文生成字幕")
        trs = [s.text for s in segs]
    style_conf = ass.read_style(work)  # 工作目录样式:edit 页设置,命令行与主页共用
    if req.bcc:
        dropped = ass.write_bcc(segs, trs, out, style_conf=style_conf)
    else:
        dropped = ass.write_ass(
            segs,
            trs,
            out,
            font=req.font,
            font_size=req.font_size,
            style_conf=style_conf,
        )
    if not req.quiet:
        if dropped:
            # 静默修复会让用户以为导出结果和编辑页完全一致,必须说明
            print(
                f"时间轴归一化:丢弃 {dropped} 条过短字幕"
                f"(时间轴重叠;B 站 CC 单轨会合并,已按后句优先截断)"
            )
        print(f"完成:{out} (渲染 {time.monotonic() - t0:.1f}s)")
    utils.dbg(
        {
            "stage": "render",
            "evt": "done",
            "work": str(work),
            "out": str(out),
            "n": len(segs),
            "dropped": dropped,
            "font": req.font,
            "font_size": req.font_size,
        }
    )
    return out


def run(req: RunRequest) -> Path:
    """整条链路:已有 ASS 且要求烧录时直接烧录,否则先 extract 再交给 finish。"""
    video = req.extract.video
    work = (
        Path(req.extract.work) if req.extract.work else workdir.WorkDir.of(video).root
    )
    # 已有 ASS 且要求烧录:跳过流水线直接烧录
    if req.burn and not req.extract.force:
        ass_file = Path(req.render.output) if req.render and req.render.output else None
        ass_file = ass_file or workdir.WorkDir.at(work).ass
        if ass_file.exists():
            print(f"已有字幕 {ass_file},跳过流水线直接烧录")
            return burn(video, ass_file)
    return finish(req, extract(req.extract))


def finish(req: RunRequest, work: Path) -> Path:
    """抽帧之后的部分:有新句则翻译,然后渲染/烧录,或打开译文调整器。

    `run` 与批量脚本(batch,已自行完成抽帧)共用这一段。
    """
    video = req.extract.video
    if req.translate is None:
        return work
    tr = req.translate
    if tr.video is None:
        # 不突变调用方的请求对象:对齐要用抽取视频的音轨
        tr = replace(tr, video=video)
    if req.extract.vision:
        # 视觉整读识别一次就给出原文+译文(重新OCR翻译也一样),force 只该重跑识别:
        # 再让文本 AI 把刚拿到的视觉译文整段重翻,既覆盖读图译文又多花一份钱
        # (2026-12-20 日志:90 段全自带译文,随后仍重翻 140 单句、13563 token)。
        # OCR 路线识别只出原文,run --force 保持全量重翻;视觉路线的缺译/坏译句
        # 仍由下面的 has_pending 兜底。
        tr = replace(tr, force=False)
    # force(run --force/重新OCR翻译,OCR 路线)必须重翻:save_work 会保留同键同原文的
    # 旧译文,只看 has_pending 会判成"无待译"而整条跳过,用户点了重跑却什么都没重翻
    t_tr = time.monotonic()
    pending = tr.force or has_pending(work)
    if pending or (tr.long is False and _needs_long_collapse(work)):
        translate(tr)
    # 没待翻的句子时不附用时(否则会显示「用时 0.0s」,看起来像翻译失败了)
    tr_dur = f"(用时 {time.monotonic() - t_tr:.1f}s)" if pending else ""
    if req.batch:
        # 批量模式无人值守:照旧直接渲染
        if req.render is None:
            return work
        return render(req.render)
    if req.burn:
        if req.render is None:
            return work
        out = render(req.render)
        return burn(video, out)
    # 单视频:不自动渲染,打开浏览器译文调整器,由用户确认后点「生成字幕」
    if not req.open_editor:
        # 网页内联任务:不阻塞任务线程,用户用主页「编辑」按钮打开调整器
        print(f"翻译完成{tr_dur},点主页「编辑」可打开译文调整器确认后生成字幕")
        return work
    from .edit import editor

    print(
        f"翻译完成{tr_dur},正在打开译文调整器……"
        "确认无误后点「生成字幕」输出 ASS(Ctrl+C 跳过)"
    )
    try:
        editor(work)
    except KeyboardInterrupt:
        print("已跳过,之后可用 jpsub edit 或 jpsub render 继续")
    return work
