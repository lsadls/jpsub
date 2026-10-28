"""流水线阶段:抽帧识别(extract)、AI 翻译(translate)、字幕渲染(render)、整条链路(run)。

调用方构造请求对象,直接拿到工作目录或产物路径;阶段内部不读命令行、不依赖 argparse。
命令行(`jpsub.cli`)、本地网页入口(`home` / `edit`)与批量脚本(`batch`)都只是 adapter:
它们把命令行参数或 HTTP 请求转成请求对象。

依赖方向:`cli / home / edit / batch → pipeline → frames / ocr / ai / ass / handoff / segment`。
本 module 不 import `jpsub.cli`。
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import ai, ass, frames, handoff, segment, settings, trigger, utils
from .cache import TranslationCache

# ---- 请求对象 ----
# settings 派生的默认值用 default_factory,在构造时读取(与 argparse 在 parse 时读取一致)。


@dataclass
class ExtractRequest:
    """抽帧 → 关键帧筛选 → OCR → segments.json。"""

    video: Path
    work: Path | None = None  # None = 按视频路径推导(utils.work_of)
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
    quiet: bool = False


@dataclass
class TranslateRequest:
    """segments.json 的待翻句子 → AI → 写回 segments.json 与缓存。"""

    work: Path
    cfg: dict | None = None  # 完整 API 配置;None = 由 api_* 与预设/环境解析
    api_base: str | None = None
    api_key: str | None = None
    model: str | None = None
    preset: str | None = None
    cache: Path | None = None
    force: bool = False
    long: bool = False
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
    """segments.json + 缓存 → ASS / BCC。"""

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


# ---- 工作目录内的产物命名 ----


def ass_path(work: Path) -> Path:
    """工作目录内的 ASS 路径:以条目名命名(去掉尾部视频 id 如 _sm29889006)。"""
    stem = re.sub(r"_[a-z]{2}\d+$", "", handoff.item_stem(work))
    return Path(work) / (stem + ".ass")


def product_out(video: Path, suffix: str) -> Path:
    """打码/烧录产物路径:工作目录内,以视频名命名。"""
    return utils.work_of(video) / (Path(video).stem + suffix)


def read_work_crop(work: Path) -> str | None:
    """读工作目录里保存的字幕区参数(crop.json {"crop": "上:下:左:右"}),无则 None。"""
    f = handoff.crop_path(work)
    if not f.is_file():
        return None
    try:
        v = json.loads(f.read_text(encoding="utf-8")).get("crop")
        return str(v) if v else None
    except Exception:  # noqa: BLE001
        return None


def resolve_crop(work: Path, crop: str) -> str:
    """抽帧前生效字幕区:显式指定的 crop(不等于默认值)优先,否则
    工作目录 crop.json > tag 匹配 settings.TAG_CROP(标签含关键词即命中)。"""
    if crop != str(settings.CROP):
        return crop
    wc = read_work_crop(work)
    if wc:
        return wc
    tags = utils.load_tags(work)
    if not tags:
        return crop
    presets = settings.CROP_PRESETS or {}
    for key, val in (settings.TAG_CROP or {}).items():
        if key in tags:
            return presets.get(val, val)
    return crop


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


def ocr_dedup(engine, items: list[tuple[bytes, Path]], on_text=None) -> list[str]:
    """按文字掩膜去重:同一画面复用已识别文本,只为新画面跑推理。

    `items` 是 [(掩膜字节, 帧路径), ...],返回与 items 等长的文本列表。
    on_text(帧路径, 文本) 每识别完一帧回调一次,供上层增量落盘缓存。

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
    texts = ocr_many(
        engine,
        [path_of[k] for k in uniq],
        on_item=lambda i, t: on_text(path_of[uniq[i]], t) if on_text else None,
    )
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
        print(f"抽到 {len(paths)} 帧 (crop={req.crop})")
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


_NO_TEXT = "\x00"  # 缓存哨兵:确认识别过且无字;空串/缺失 = 未完成,续跑时重 OCR


def _cache_val(text: str) -> str:
    """写入缓存:空文本换成哨兵,与「未识别」区分开。"""
    return text if text else _NO_TEXT


def _cache_text(val: str) -> str:
    """读出缓存:哨兵还原为空文本。"""
    return "" if val == _NO_TEXT else val


def _ocr_cache_meta() -> dict:
    """OCR 缓存元数据:引擎/语言变化时旧缓存整体作废(如把 CHN_ENG 改成 JAP)。"""
    return {
        "v": 2,  # v2:空文本存 _NO_TEXT 哨兵;v1 的空串是真实无字,加载时迁移
        "provider": settings.OCR_PROVIDER,
        "language": settings.ocr_language(),
        "upscale": bool(settings.OCR_UPSCALE),
        "model": settings.OCR_MODEL,
    }


def _load_ocr_cache(path: Path | None, force: bool) -> dict:
    """读工作目录 OCR 缓存;--force 忽略;元数据(引擎/语言)不匹配则全部作废。"""
    if not path or force or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    meta = data.get("__meta__") if isinstance(data, dict) else None
    if not isinstance(meta, dict) or {
        k: v for k, v in meta.items() if k != "v"
    } != {k: v for k, v in _ocr_cache_meta().items() if k != "v"}:
        return {}  # 引擎/语言变了,旧识别结果不可信
    data.pop("__meta__", None)
    if meta.get("v") != 2:
        # v1 旧缓存:空串 = 真实识别过但无字,迁移为哨兵
        data = {k: _cache_val(v) for k, v in data.items()}
    else:
        # v2:空串 = 未完成占位(中断),当作不存在,续跑重 OCR
        data = {k: v for k, v in data.items() if v != ""}
    return data


def _save_ocr_cache(path: Path | None, cache: dict) -> None:
    if not path or not cache:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({**cache, "__meta__": _ocr_cache_meta()}, ensure_ascii=False),
        encoding="utf-8",
    )


def ocr_segments(
    req: ExtractRequest, extract_dir: Path, engine, work: Path | None = None
) -> tuple[list[segment.Segment], list[Path]]:
    """抽帧 -> 筛选 -> OCR。返回 (字幕段列表, 真正送入 OCR 的帧路径)。"""
    paths, spans, masks, cores, frame_dur, offset = select_keyframes(req, extract_dir)
    key_idx = [k for _, _, k in spans]
    # 无字帧靠 predict 内部跳过 rec,空文本在 build_segments 里被丢弃,无需额外检测
    # OCR 缓存:已识别过的帧序号/文本存工作目录,重跑时直接复用(--force 时忽略,全部重识别)
    ocr_cache_path = handoff.ocr_cache_path(work) if work else None
    ocr_cache: dict[str, str] = _load_ocr_cache(ocr_cache_path, req.force)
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
    _save_ocr_cache(ocr_cache_path, ocr_cache)

    def _flush(p: Path, text: str) -> None:
        """每识别完一帧就落盘缓存,中断重跑不用从头再识别。"""
        ocr_cache[p.name] = _cache_val(text)
        _save_ocr_cache(ocr_cache_path, ocr_cache)

    fresh = ocr_dedup(engine, todo, on_text=_flush) if todo else []
    for (mask, p), text in zip(todo, fresh):
        ocr_cache[p.name] = _cache_val(text)
    _save_ocr_cache(ocr_cache_path, ocr_cache)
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

    print(f"合并为 {len(segs)} 条字幕")
    utils.dbg(
        {
            "stage": "segment",
            "evt": "merged",
            "n": len(segs),
            "segs": [[round(s.start, 3), round(s.end, 3), s.text] for s in segs],
        }
    )
    return segs, ocr_paths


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
    """批量模式阶段B:读取 _batch 元数据,OCR 关键帧,产出 segments.json。

    quiet=True 时不打印中间统计(缓存/去重/合并),由调用方统一展示。
    """

    def _say(msg: str):
        if not quiet:
            print(msg)

    bdir = handoff.hidden_dir(work) / "_batch"
    meta = json.loads((bdir / "meta.json").read_text(encoding="utf-8"))
    fps = meta["fps"]
    offset = meta["offset"]
    spans = [tuple(s) for s in meta["spans"]]
    frame_dur = 1.0 / fps
    frames_ = [bdir / f for f in meta["frames"]]
    hashes = meta["hashes"]

    ocr_cache_path = handoff.ocr_cache_path(work)
    ocr_cache: dict[str, str] = _load_ocr_cache(ocr_cache_path, force)
    todo = [(h, p) for h, p in zip(hashes, frames_) if p.name not in ocr_cache]
    if len(todo) < len(frames_):
        _say(f"OCR 缓存:复用 {len(frames_) - len(todo)} 帧,新识别 {len(todo)} 帧")
    # OCR 前先落盘占位(空串=未完成,中断重跑会重识别),缓存随时反映当前进度
    for _, p in todo:
        ocr_cache.setdefault(p.name, "")
    _save_ocr_cache(ocr_cache_path, ocr_cache)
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
        _save_ocr_cache(ocr_cache_path, ocr_cache)
        if progress:
            progress(i + 1, len(uniq_paths))
    saved = len(todo) - len(uniq)
    if saved:
        _say(f"重复画面去重:识别 {len(uniq)}/{len(todo)} 帧,省 {saved} 次 OCR")
    text_of = dict(zip(uniq.keys(), fresh))
    for h, p in todo:
        ocr_cache[p.name] = _cache_val(text_of[h])
    _save_ocr_cache(ocr_cache_path, ocr_cache)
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


def save_work(
    req: ExtractRequest, segs: list[segment.Segment], work: Path, *, fresh: bool = False
) -> Path:
    """把 OCR 段落写进工作目录(单视频与批量模式共用):

    - segments.json 覆盖前自动备份到 backup/<时间戳>/;
    - fresh=True(刚跑完 OCR)或没有原始备份时,同步写 segments.orig.json。

    原文/译文统一以 segments.json 为准。
    """
    cache = TranslationCache(req.cache or handoff.cache_path(work))
    comment_path = handoff.comment_path(work)  # download --comment 写入的视频描述
    comment = (
        comment_path.read_text(encoding="utf-8").strip()
        if comment_path.exists()
        else None
    )
    seg_file = handoff.seg_path(work)
    orig_file = work / handoff.ORIG_NAME
    if seg_file.exists():
        # 已有识别结果:同键同原文的段保留旧 tr 快照(重跑免重翻,含 --force)
        # 键用纯秒数表示(0.01s 精度),旧军方时间键体系已废弃
        old = {f"{s.start:.2f}-{s.end:.2f}": s for s in handoff.read_segments(seg_file)}
        for s in segs:
            o = old.get(f"{s.start:.2f}-{s.end:.2f}")
            if o and o.text == s.text and not handoff.is_untranslated(o.tr or ""):
                s.tr = o.tr
    utils.backup(work, seg_file, orig_file)  # 覆盖前备份
    handoff.write_segments(
        segs,
        seg_file,
        comment=comment,
        long=handoff.read_meta(seg_file).get("long") if seg_file.exists() else None,
    )
    if fresh or not orig_file.exists():
        handoff.save_orig(segs, work)  # OCR 原始备份(调整器「还原改动」用)
    if not req.quiet:
        print(f"工作目录:{work}")
        todo = handoff.pending_texts(segs, cache)
        print(f"待翻译 {len(todo)} 句(共 {len(segs)} 段)")
        if todo:
            print("默认将自动调用 AI 翻译;加 --notrans 可停在此步")
    return work


# ---- 名词对照表 / 长文翻译 ----


def load_glossary(work: Path, extra: Path | None = None) -> dict[str, str]:
    """加载名词对照表:全局 ~/.jpsub/glossary.txt + 工作目录 glossary.txt + settings 指定文件,
    extra 指定的文件优先级最高(后加载覆盖同名词条)。"""
    paths = [Path.home() / ".jpsub" / "glossary.txt", Path(work) / "glossary.txt"]
    cfg_file = settings.GLOSSARY_FILE
    if cfg_file:
        paths.append(Path(cfg_file).expanduser())
    if extra:
        paths.append(Path(extra))
    gloss: dict[str, str] = {}
    for p in paths:
        if not p.exists():
            continue
        for ln in p.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            k, _, v = ln.partition("\t")  # Tab 分隔;无 Tab 时回退首个空白
            if not _:
                k, _, v = ln.partition(" ")
            k, v = k.strip(), v.strip()
            if k and v:
                gloss[k] = v
    return gloss


def long_translate(
    items: list[tuple[str, str]],
    cfg: dict,
    *,
    comment: str | None = None,
    glossary: dict[str, str] | None = None,
    quiet: bool = False,
    cache: TranslationCache | None = None,
    on_item=None,
    src_lang: str | None = None,
    to_lang: str | None = None,
    prompt_file: str | None = None,
    tags: str | None = None,
    fail_log: str | None = None,
) -> dict[str, str]:
    """长文模式(--long):每条原文按「。」拆成单句,逐句单独翻译后按原序拼回。

    单句失败只丢那一句(以[[原文]]占位),不会毁掉整条;拆出的重复句子只翻一次。
    cache 传入时单句译文进缓存(跳过已缓存句);on_item(key, 合并译文) 在每条
    原文的全部句子翻完后回调,供调用方实时写回。
    """
    split_of: list[list[str]] = []
    sents: list[str] = []
    seen: set[str] = set()
    for _k, t in items:
        # 拆句:见 handoff.split_sents(引号感知,闭引号后必拆)
        parts = handoff.split_sents(t)
        split_of.append(parts)
        for p in parts:
            if p not in seen:
                seen.add(p)
                sents.append(p)
    # 单句先查缓存,命中直接用,只把没缓存的发给 AI
    got: dict[str, str] = {}
    todo: list[tuple[str, str]] = []
    for s in sents:
        v = cache.get(s) if cache else None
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
            if cache is not None and v and not handoff.is_bad_tr(v):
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
        for p in parts:
            tr = got.get(p, "")
            buf.append(tr if tr and not handoff.is_bad_tr(tr) else f"[[{p}]]")
        out[k] = "".join(buf)
        if on_item:
            on_item(k, out[k])
    return out


def expand_long_segments(
    segs: list[segment.Segment], cache: TranslationCache | None
) -> tuple[list[segment.Segment], int]:
    """长文模式收尾:把拆句翻译的段展开成单句段(每句一个 Segment)。

    时间按句长比例分配;每句译文取单句缓存,缺失句以[[原句]]占位。
    某段若拆出的句子缺缓存、而整条译文又是有效合并译文(旧普通模式产物,
    无法对应到句),保持整条不拆。返回(新段列表, 展开的段数)。"""
    out: list[segment.Segment] = []
    n = 0
    for s in segs:
        parts = handoff.split_sents(s.text) if s.text else []
        if len(parts) <= 1:
            out.append(s)
            continue
        trs = [cache.get(p) if cache else None for p in parts]
        missing = [p for p, tr in zip(parts, trs) if not tr or handoff.is_bad_tr(tr)]
        merged_bad = bool(s.tr) and handoff.is_bad_tr(s.tr)
        if missing and not merged_bad:
            out.append(s)  # 对应不到句,保持整条
            continue
        total = sum(len(p) for p in parts)
        t0, t1, cur = s.start, s.end, s.start
        for p, tr in zip(parts, trs):
            end = round(cur + (t1 - t0) * len(p) / total, 3)
            out.append(
                segment.Segment(
                    cur,
                    end,
                    p,
                    tr=tr if tr and not handoff.is_bad_tr(tr) else f"[[{p}]]",
                )
            )
            cur = end
        n += 1
    return out, n


def has_pending(work: Path) -> bool:
    """segments.json 是否有未翻译的句子。"""
    p = handoff.seg_path(work)
    if not p.exists():
        return False
    segs = handoff.read_segments(p)
    cache = TranslationCache(handoff.cache_path(work))
    return bool(handoff.pending_texts(segs, cache))


# ---- 烧录 ----


def burn(video: Path, ass_file: Path) -> Path:
    """用 ffmpeg 把 ASS 字幕烧录进视频,输出工作目录内 <视频名>.burned.mp4。"""
    import subprocess

    out = product_out(video, ".burned.mp4")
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


def extract(req: ExtractRequest) -> Path:
    """抽帧 → 筛选 → OCR,产出工作目录内的 segments.json;预览模式只留帧。"""
    work = Path(req.work) if req.work else utils.work_of(req.video)
    work.mkdir(parents=True, exist_ok=True)
    # --extract-only 或 --selected-only 任一出现:只抽帧不 OCR,并保留截图
    preview = req.preview or req.selected_only
    keep = work  # 预览模式下帧保存到工作目录
    extract_dir = Path(tempfile.mkdtemp(prefix="jpsub_"))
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
                saved_frames = [all_frames[sp[2]] for sp in spans]
                print(f"筛选出 {len(saved_frames)}/{len(all_frames)} 帧")
            else:
                saved_frames = all_frames
            keep.mkdir(parents=True, exist_ok=True)
            for stale in list(keep.glob("frame_*.jpg")) + list(keep.glob("frame_*.webp")):
                stale.unlink()
            for fp in saved_frames:
                shutil.copy2(fp, keep / fp.name)
            print(f"保留 {len(saved_frames)} 帧 -> {keep}")
        else:
            seg_file = handoff.seg_path(work)
            if seg_file.exists() and not req.force:
                # 已有识别结果:跳过抽帧/OCR,直接沿用(--force 可强制重跑)
                print(f"已有 {seg_file},跳过 OCR(--force 可强制重跑)")
                segs = handoff.read_segments(seg_file)
                return save_work(req, segs, work, fresh=False)
            engine = req.engine or make_engine()
            segs, _ = ocr_segments(req, extract_dir, engine, work=work)
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)

    if preview:
        print(f"仅抽帧完成 -> {keep}")
        return work

    return save_work(req, segs, work, fresh=True)


def translate(req: TranslateRequest) -> Path:
    """翻译工作目录里的 segments.json:待翻句子发给 AI,译文写回段的 tr 并落盘。"""
    quiet = req.quiet
    work = Path(req.work)
    seg_file = handoff.seg_path(work)
    if not seg_file.exists():
        raise SystemExit(f"错误:找不到 {seg_file},先运行 extract")
    cache = TranslationCache(req.cache or handoff.cache_path(work))
    segs = handoff.read_segments(seg_file)

    def _expand_and_write() -> None:
        """长文模式收尾:把拆句翻译的段展开成单句段并落盘(已展开则为空操作)。"""
        new, n = expand_long_segments(segs, cache)
        if not n:
            return
        segs[:] = new
        cache.save()
        handoff.write_segments(
            segs,
            seg_file,
            comment=handoff.read_meta(seg_file).get("comment"),
            long=True,
        )
        if not quiet:
            print(f"长文拆句:{n} 条已展开为单句段")

    if req.force:
        utils.backup(work, seg_file)  # 重翻会覆盖全部译文,先备份
        texts = list(dict.fromkeys(s.text for s in segs if s.text))
    else:
        # 段上缺译文但缓存有的(如手工删了 tr):直接回填,不当作待翻重花钱
        backfilled = 0
        for s in segs:
            if s.text and not (s.tr and not handoff.is_bad_tr(s.tr)):
                v = cache.get(s.text)
                if v and not handoff.is_untranslated(v):
                    s.tr = v
                    backfilled += 1
        if backfilled and not quiet:
            print(f"从缓存回填 {backfilled} 条缺失译文")
        texts = handoff.pending_texts(segs, cache)
    long_flag = bool(req.long)  # 写入 segments.json 供 edit 自动开长文
    if not texts:
        if not quiet:
            print("没有待翻译的句子(全部已译,--force 可强制重翻)")
        if long_flag:
            handoff.write_meta(seg_file, long=True)  # 长文标记写进元信息,edit 自动展开
            _expand_and_write()  # 旧版 long 产物仍是整条,这里补展开
        return seg_file
    items = [(t, t) for t in texts]  # 键即原文,译文按原文回填各段
    utils.backup(work, seg_file)  # 翻译结果会写回 segments,先备份
    cfg = req.cfg or ai.resolve_config(
        api_base=req.api_base,
        api_key=req.api_key,
        model=req.model,
        preset=req.preset,
    )
    comment = req.comment  # 命令行/请求显式指定优先
    if comment is None:
        comment = handoff.read_meta(seg_file).get("comment")
    tags = utils.load_tags(work)  # 原视频标签:随 system 一次性发给 AI 供参考题材风格
    if tags and not quiet:
        print(f"视频标签:{tags}")
    if not long_flag:
        for key in settings.TAG_LONG or ():
            if key in tags:
                long_flag = True  # 强制长文模式;想关可清空 settings.TAG_LONG
                if not quiet:
                    print(f"标签命中 {key},自动启用长文模式")
                break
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
        """把累积译文写回 segments(含 [[未译]] 占位)与缓存并落盘。"""
        n = 0
        for s in segs:
            tr = acc.get(s.text)
            if tr is None:
                continue
            s.tr = tr  # 含未译占位:调整器里橙色显示,可重翻
            if not handoff.is_untranslated(tr):
                cache.put(s.text, tr)
                n += 1
        cache.save()  # 长文模式的单句缓存也在此落盘(中断续翻的关键)
        if acc:
            handoff.write_segments(
                segs,
                seg_file,
                comment=handoff.read_meta(seg_file).get("comment"),
                long=long_flag,
            )
        if n and not quiet:
            print(f"译文已写回 {seg_file}(新翻译 {n} 句)")

    def _run(bs: int, todo: list[tuple[str, str]]):
        # 普通翻译也走并发对话:实测比单对话更省 token(历史不滚雪球)且更快
        return ai.translate_texts_parallel(
            todo,
            cfg,
            concurrency=ai.calc_concurrency(todo),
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
            # 含 [[原文]] 占位(该条有失败句)也写回 segments,替换掉旧的脏译文;
            # 只是整条不进缓存,下次续翻只重翻失败的单句
            for s in segs:
                if s.text == k:
                    s.tr = merged
            if "[[" not in merged:
                cache.put(k, merged)
            cache.save()
            handoff.write_segments(
                segs,
                seg_file,
                comment=handoff.read_meta(seg_file).get("comment"),
                long=True,
            )

        try:
            long_translate(
                items,
                cfg,
                comment=comment,
                glossary=glossary or None,
                quiet=quiet,
                cache=cache,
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
                raise SystemExit(f"\n提醒:{e}(已翻译部分已写回 segments,可充值后续翻)") from None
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
            raise SystemExit(f"\n提醒:{e}(已翻译部分已写回 segments,可充值后续翻)") from None
        raise
    _persist()
    return seg_file


def render(req: RenderRequest) -> Path:
    """用 segments.json + 缓存生成 ASS(或 BCC);完全没有译文时用日文原文。"""
    work = Path(req.work)
    seg_file = handoff.seg_path(work)
    cache = TranslationCache(req.cache or handoff.cache_path(work))
    segs = handoff.read_segments(seg_file)
    out = Path(req.output) if req.output else ass_path(work)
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
        ass.write_bcc(segs, trs, out, style_conf=style_conf)
    else:
        ass.write_ass(
            segs,
            trs,
            out,
            font=req.font,
            font_size=req.font_size,
            style_conf=style_conf,
        )
    if not req.quiet:
        print(f"完成:{out}")
    utils.dbg(
        {
            "stage": "render",
            "evt": "done",
            "work": str(work),
            "out": str(out),
            "n": len(segs),
            "font": req.font,
            "font_size": req.font_size,
        }
    )
    return out


def run(req: RunRequest) -> Path:
    """整条链路:已有 ASS 且要求烧录时直接烧录,否则先 extract 再交给 finish。"""
    video = req.extract.video
    work = Path(req.extract.work) if req.extract.work else utils.work_of(video)
    # 已有 ASS 且要求烧录:跳过流水线直接烧录
    if req.burn and not req.extract.force:
        ass_file = Path(req.render.output) if req.render and req.render.output else None
        ass_file = ass_file or ass_path(work)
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
    if has_pending(work):
        translate(req.translate)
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
    from .edit import editor

    print("翻译完成,正在打开译文调整器……确认无误后点「生成字幕」输出 ASS(Ctrl+C 跳过)")
    try:
        editor(work)
    except KeyboardInterrupt:
        print("已跳过,之后可用 jpsub edit 或 jpsub render 继续")
    return work
