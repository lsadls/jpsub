"""译文调整系统:浏览器编辑 .jpsub/screens.json(改译文/删字幕/新增字幕),保存后可直接生成 ASS。

用法:`jpsub edit <工作目录或视频>`,模仿打码选取器的交互:
- 左侧为可播放视频(/video 走 Range 流式),下方联动精细时间轴(色块=每条字幕起止,可横向拖动扫动/点块跳转),空格播放/暂停;
- 每行 = 一条字幕(时间轴 + 日文原文 + 中文译文),改动即写回 screens.json 的子项;
- 译文置空/删除行 = 删除该条字幕;`[[原句]]` 占位行橙色提示;
- 可新增字幕(时间轴+文本);时间轴输入兼容 mm:ss / 秒数,保存时统一为军方时间键;
- 长文折叠按屏显示,拆没拆句看屏结构(屏拆出多个子项即拆过句);
- 「还原改动」选中历史备份即还原到该备份,不选则还原到识别基线(还原前先备份当前);
- 「生成字幕」按钮等价于 `jpsub render <工作目录>`;
- 「字幕样式」组设置文字颜色/描边颜色/描边宽度/位置,改动即存工作目录
  `.jpsub/style.json`,生成字幕、烧录、主页烧录与命令行 render 共用。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from . import ass, handoff, pipeline, settings, webapp, webassets, workdir
from .frames import video_duration


def _read_rows(work: Path) -> list[dict]:
    """读 .jpsub/screens.json 的子项为行列表,按时间排序;未译段显示占位标记。

    另附 sents(长文切句+缓存单句译文),供页面勾「长文」时展开显示:只给带整屏
    原文(屏 text)的 OCR 屏。视觉整读屏的子项就是模型按句拆好的字幕,长文模式
    也直接用 screens.json 的子项,不再按缓存单句键另拆一遍(视觉整读只把整条原文
    →整条译文写缓存,另拆会每句都显示 [[原句]] 占位)。"""
    wd = workdir.WorkDir.at(work)
    screens = handoff.read_screens(wd.screens)
    cache = None
    cp = wd.cache
    if cp.exists():
        from .cache import TranslationCache

        cache = TranslationCache(cp)
    rows = []
    for sc in screens:
        for s in sc.segments:
            src = s.text or ""
            parts = handoff.merge_short_sents(handoff.split_sents(src))
            unt = not s.tr or handoff.is_bad_tr(s.tr, src)
            sents = (
                [{"s": p, "t": cache.get(p) or ""} for p in parts]
                if cache is not None and sc.text and len(parts) > 1
                else []
            )
            rows.append(
                {
                    "start": s.start,
                    "end": s.end,
                    "src": src,
                    "unt": unt,  # 未译/占位:页面据此标橙,不再靠比对固定标记文本
                    "text": handoff.orig_mark(src) if unt else (s.tr or ""),
                    "bad": bool(
                        s.tr and handoff.is_junk_tr(s.tr)
                    ),  # 混入拒绝语:显示原文但标橙,续翻会重翻
                    "sents": sents,
                }
            )
    rows.sort(key=lambda r: (r["start"], r["end"]))
    return rows


def _save_rows(
    work: Path, rows: list[dict], name: str = "", *, backup: bool = True
) -> int:
    """行列表写回 screens.json(按屏重叠归回旧屏):译文置空/删除行 = 删除该字幕;
    译文为空或占位标记([[原句]]) = 保持未译。新增行(src 为空)文本即译文。
    backup=False 用于自动保存:只落盘,不建备份。"""
    from .segment import Segment

    wd = workdir.WorkDir.at(work)
    cache = None
    segs: list[Segment] = []
    bad = 0  # 时间无法解析的行数:全部丢光时整份会被写空,必须报错而不是静默成功
    for idx, r in enumerate(rows, 1):
        try:
            start, end = float(r["start"]), float(r["end"])
        except TypeError, ValueError, KeyError:
            bad += 1
            continue
        if start < 0 or end < 0:
            raise ValueError(f"第 {idx} 行:时间不能是负数")
        if end < start:  # 倒序会让 ASS/ffmpeg 出怪现象:报错而不是悄悄改数据
            raise ValueError(f"第 {idx} 行:结束时间早于开始时间")
        if end == start:  # 零时长字幕在 ASS 里不显示,垫 0.05 秒
            end = start + 0.05
        src = str(r.get("src", "")).strip()
        t = str(r.get("text", "")).strip()  # 保留换行,渲染 ASS 时转 \N
        if handoff.is_untranslated(t):
            segs.append(Segment(start, end, src, tr=None))  # 保持未译
            continue
        if not t:
            continue  # 空行不写 = 删除
        # 原文留空就写空(不再用 `src or t` 兜底):那样会把「只填译文」的新增行写成
        # 原文=译文,原文被污染后翻译/校对都当它有日文原文。
        segs.append(Segment(start, end, src, tr=t))
        # 长文拆分句:译文进缓存,长文续翻直接复用。页面展开态会自动保存,
        # 没句译文的行 text 就是 [[原句]] 占位——占位不是译文,绝不能进缓存。
        if r.get("long") and src and not handoff.is_bad_tr(t, src):
            from .cache import TranslationCache

            cache = cache or TranslationCache(wd.cache)
            cache.put(src, t)
    if bad and not segs:
        # 一行都没解析出来:多半是请求体被截断/老版本页面。此时落盘等于清空
        # screens.json,直接报错让前端提示,不要拿空列表覆盖用户数据。
        raise ValueError(f"{bad} 行时间无法解析,未保存")
    segs.sort(key=lambda s: s.start)
    if cache is not None:
        cache.save()
    sp = wd.screens
    if backup:
        wd.backup(sp, name=name)  # 覆盖前备份(自动保存不建)
    handoff.write_segments(segs, sp)
    return len(segs)


def _tr_worker(editor, req: pipeline.TranslateRequest) -> None:
    """后台翻译线程:跑 pipeline.translate,输出经共享 LineCapture 收集进 tr_log。"""
    import contextlib

    from . import progress

    def _on_line(line: str) -> None:
        log = editor.tr_log
        if line.startswith("[第 ") and log and log[-1].startswith("[第 "):
            log[-1] = line  # 翻译进度原地刷新,不刷屏
        else:
            log.append(line)
            if len(log) > 500:
                del log[:-500]
        editor.publish_tr()

    editor.tr_busy = True
    editor.tr_log = []
    editor.publish_tr()
    try:
        with (
            contextlib.redirect_stdout(progress.LineCapture(_on_line)),
            contextlib.redirect_stderr(progress.LineCapture(_on_line)),
        ):
            pipeline.translate(req)
        editor.tr_log.append("✅ 已完成")
    except SystemExit as e:
        editor.tr_log.append(f"❌ {e}")
    except Exception as e:  # noqa: BLE001
        editor.tr_log.append(f"❌ {e}")
    finally:
        editor.tr_busy = False
        editor.publish_tr()  # 最后一帧:页面据此重载/提示


def _find_video(work: Path) -> Path | None:
    """新布局:视频在工作目录内。"""
    return workdir.WorkDir.at(work).video()


def _make_ass_style(subs, style_conf: dict | None = None) -> None:
    """给 SSAFile 配置与 ass.write_ass 相同的 Default 样式(含工作目录字幕样式)。"""
    import pysubs2

    style = pysubs2.SSAStyle()
    style.fontname = "Noto Sans CJK SC"
    style.fontsize = 54
    ass._apply_style(style, style_conf or ass.default_style())
    subs.styles["Default"] = style


def _bcc2ass(src: Path, style_conf: dict | None = None) -> Path:
    """必剪 .bcc(JSON) → .ass,输出在源文件旁。"""
    import pysubs2

    data = json.loads(src.read_text(encoding="utf-8"))
    subs = pysubs2.SSAFile()
    _make_ass_style(subs, style_conf)
    for ev in data.get("body", []):
        text = str(ev.get("content", "")).replace("\n", "\\N").strip()
        if not text:
            continue
        subs.append(
            pysubs2.SSAEvent(
                start=int(float(ev.get("from", 0)) * 1000),
                end=int(float(ev.get("to", 0)) * 1000),
                text=text,
            )
        )
    out = src.with_suffix(".ass")
    subs.save(str(out), encoding="utf-8")
    return out


def _ass2bcc(src: Path) -> Path:
    """.ass → 必剪 .bcc(JSON),输出在源文件旁。"""
    import pysubs2

    subs = pysubs2.load(str(src), encoding="utf-8")
    body = [
        {
            "from": round(e.start / 1000, 3),
            "to": round(e.end / 1000, 3),
            "location": 1,
            "content": e.plaintext.strip(),
        }
        for e in subs.events
        if not e.is_comment and e.plaintext.strip()
    ]
    out = src.with_suffix(".bcc")
    out.write_text(
        json.dumps(
            {
                "float": 1,
                "font_size": 0.4,
                "font_opacity": 70,
                "spatial_type": 0.6,
                "line_alignment": 1,
                "font_border_width": 0,
                "font_border_opacity": 70,
                "shadow_width": 0,
                "font_spacing": 0,
                "body": body,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return out


def _resolve_file(editor: Editor, f: str) -> Path:
    """按文件选择器的值找文件:只认文件名,在工作目录/其父目录里找。

    前端只发 ``files[0].name``;先前"绝对路径直用"等于把 /conv 与烧录的读写
    放宽到任意路径,而 /conv 是原地覆盖输出(.ass↔.bcc),可被用来改写别处的文件。
    """
    name = Path(str(f).strip().replace("\\", "/")).name
    if not name:
        raise FileNotFoundError("文件名不能为空")
    for base in (editor.work.root, editor.work.root.parent):
        src = base / name
        if src.is_file():
            return src
    raise FileNotFoundError(f"工作目录里找不到 {name}")


# ---- GET ----


def _h_ping(req: webapp.Request) -> None:
    req.send_json({})


def _h_boot(req: webapp.Request) -> None:
    """GET:页面初始数据(时长/行/样式/长文标记/播放速度)。

    从前这些值内联在页面模板的 ``<script>`` 里,必须靠 ``js_json`` 转义字幕原文;
    现在改为一次 JSON 请求:数据不再进入 HTML/JS 文本,天然不会被 ``</script>``
    提前闭合。数据文件坏掉时返回 ``ok:false`` + 中文原因,页面直接显示。
    """
    p = req.app
    try:
        rows = [
            {k: r[k] for k in ("start", "end", "src", "text", "sents")}
            for r in p.rows()
        ]
        screens = handoff.read_screens(p.work.screens)
    except Exception as e:  # noqa: BLE001  screens.json 半截/手改坏
        req.send_json(
            {
                "ok": False,
                "err": webapp.data_error(
                    "screens.json", e, hint="可从工作目录的 .jpsub/backup/ 恢复"
                ),
            }
        )
        return
    req.send_json(
        {
            "ok": True,
            "page": "edit",
            "dur": p.duration if p.video else 1,
            "hasVid": bool(p.video),
            "rate": max(
                0.1, float(getattr(settings, "EDIT_PLAYBACK_RATE", 1.0) or 1.0)
            ),
            "rows": rows,
            "screens": [{"start": sc.start, "end": sc.end} for sc in screens],
            "style": ass.read_style(p.work.root),
            "styleDefault": ass.default_style(),
            "long": handoff.is_split(screens),  # 拆没拆句看屏结构
            "title": p.work.name,
        }
    )


def _h_backups(req: webapp.Request) -> None:
    names = req.app.work.backup_names("screens.json")
    req.send_json({"ok": True, "names": names})


def _h_index(req: webapp.Request) -> None:
    try:
        req.app.rows()  # 坏的 screens.json 要在渲染时就暴露,而不是让页面拿到空列表
        req.page(_render_page(req.app))
    except Exception as e:  # noqa: BLE001  screens.json 半截/手改坏
        req.page(webapp.broken_page(req.app.work.screens, e, kind="segments"))


def _h_video(req: webapp.Request) -> None:
    if not req.app.video:
        req.error(404)
        return
    req.video(req.app.video)


# ---- POST ----


def _h_quit(req: webapp.Request) -> None:
    """POST /quit {from:"button"|"pagehide"}:页面要求退出。

    ``from=pagehide`` 表示"页面可能只是刷新/页内重载":那种情况要等到没有新页面
    连回 SSE 才真的退出,否则刷新一下进程就没了(页面上就是「程序已退出」)。
    """
    src = webapp.quit_source(req)
    if src is None:
        return
    req.send_json({"ok": True})
    req.app.idle.on_quit(page_gone=src == "pagehide")


def _h_save(req: webapp.Request) -> None:
    try:
        data = req.json()
        rows = data["rows"]
        # 翻译线程在写同一份 screens.json:此时的保存一定互相覆盖,直接拒绝并说明
        if req.app.tr_busy:
            req.send_json(
                {
                    "ok": False,
                    "err": "翻译进行中,完成后再保存(期间的编辑不会被保存)",
                }
            )
            return
        with req.app.save_lock:
            cnt = _save_rows(
                req.app.work.root,
                rows,
                name=str(data.get("name", "") or ""),
                backup=not data.get("auto"),
            )
        req.send_json({"ok": True, "n": cnt})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_unt(req: webapp.Request) -> None:
    # 标为未译:删除缓存里的旧译文,之后主页「续翻」按钮只会重翻这句;
    # 段落内容由客户端标脏后自动保存落盘
    try:
        b = req.json()
        rows = b["rows"]
        i = int(b["i"])
        from .cache import TranslationCache

        cache = TranslationCache(req.app.work.cache)
        cache.remove(str(rows[i].get("src", "")))
        cache.save()
        req.send_json({"ok": True})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_translate(req: webapp.Request) -> None:
    # 后台线程跑翻译(续翻/重翻),进度经 SSE 的 tr 通道推送(见 publish_tr)
    b = req.json() if req.body else {}
    # long 是「长文」勾选框的显式状态:取消勾选=false 必须压过 settings.TAG_LONG
    # 的标签自动启用;请求里没带该键(旧页面)才按 None=未指定处理
    tr_req = pipeline.TranslateRequest(
        work=req.app.work.root,
        long=bool(b["long"]) if "long" in b else None,
        force=bool(b.get("force")),
    )
    # tr_busy 由 _tr_worker 置位,线程真正跑起来前的窗口期能挤进第二个请求,
    # 双击「续翻」就会有两个 translate 并发写 cache.json/screens.json
    with req.app.tr_lock:
        if req.app.tr_busy:
            req.send_json({"ok": False, "err": "已有翻译任务在进行"})
            return
        req.app.tr_busy = True
    threading.Thread(target=_tr_worker, args=(req.app, tr_req), daemon=True).start()
    req.send_json({"ok": True})


def _h_conv(req: webapp.Request) -> None:
    try:
        src = _resolve_file(req.app, req.json().get("file", ""))
        ext = src.suffix.lower()
        if ext == ".bcc":
            out = _bcc2ass(src, ass.read_style(req.app.work.root))
        elif ext == ".ass":
            out = _ass2bcc(src)
        else:
            raise ValueError("扩展名必须是 .bcc 或 .ass")
        req.send_json({"ok": True, "out": str(out)})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_render(req: webapp.Request) -> None:
    try:
        b = req.json() if req.body else {}
        req.app.save_style(b.get("style"))
        out = req.app.run_render(bcc=b.get("fmt", "bcc") == "bcc")
        req.send_json({"ok": True, "out": str(out)})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_style(req: webapp.Request) -> None:
    try:
        style = req.app.save_style(req.json().get("style"))
        req.send_json({"ok": True, "style": style})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_restore(req: webapp.Request) -> None:
    try:
        try:
            name = str(req.json().get("name", "") or "").strip()
        except ValueError:  # 非法 JSON 视为未指定备份(与改动前一致)
            name = ""
        wd = req.app.work
        if name:
            src = wd.backup_src(name, "screens.json")
            screens = handoff.read_screens(src)
            wd.backup(wd.screens)  # 还原前备份当前状态
            handoff.write_screens(screens, wd.screens)
            n = len(handoff.flatten(screens))
        else:
            wd.backup(wd.screens)  # 还原前备份当前状态
            n = wd.restore_baseline()
        req.send_json({"ok": True, "n": n})
    except FileNotFoundError as e:
        req.send_json({"ok": False, "err": webapp.short_err(e)})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_burn(req: webapp.Request) -> None:
    try:
        b = req.json()
        req.app.save_style(b.get("style"))
        f = str(b.get("file", "") or "").strip()
        ass_file = _resolve_file(req.app, f) if f else None
        out = req.app.run_burn(ass_file)
        req.send_json({"ok": True, "out": str(out)})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _routes(editor: Editor) -> list[webapp.Route]:
    """译文调整器的端点表:顺序与改造前的 if/elif 链一致,兜底 404 由骨架负责。"""
    return [
        webapp.Route("GET", "/ping", _h_ping),
        webapp.Route("GET", "/api/boot", _h_boot),
        webapp.Route("GET", "/backups", _h_backups),
        webapp.Route("GET", "/", _h_index),
        webapp.Route("GET", "/video", _h_video),
        webapp.Route("POST", "/quit", _h_quit),
        webapp.Route("POST", "/save", _h_save),
        webapp.Route("POST", "/unt", _h_unt),
        webapp.Route("POST", "/translate", _h_translate),
        webapp.Route("POST", "/conv", _h_conv),
        webapp.Route("POST", "/render", _h_render),
        webapp.Route("POST", "/style", _h_style),
        webapp.Route("POST", "/restore", _h_restore),
        webapp.Route("POST", "/burn", _h_burn),
    ]


class Editor:
    def __init__(self, work: Path):
        self.work = workdir.WorkDir.at(work)
        self.video = _find_video(work)
        self.duration = video_duration(self.video) if self.video else 0.0
        # 保存/翻译互斥:ThreadingHTTPServer 下 /save 每次一条线程,自动保存与手点
        # 保存、翻译线程写 screens.json 都会撞车(整份覆盖,后写者赢)
        self.save_lock = threading.Lock()
        self.tr_lock = threading.Lock()
        self.tr_busy = False  # 翻译任务进行中标记
        self.tr_log: list[str] = []  # 翻译任务输出(进度)

        self.app = webapp.App(self, _routes(self), ports=range(8775, 8785), idle=True)
        self.publish_tr()  # 初始一帧:页面连上就能显示当前翻译状态

    def publish_tr(self) -> None:
        """把翻译状态推给页面(替代 /trstatus 轮询)。"""
        self.app.hub.publish("tr", {"busy": self.tr_busy, "log": self.tr_log[-8:]})

    @property
    def srv(self):
        """HTTP 服务(由骨架持有);验收脚本与 ``editor()`` 读它。"""
        return self.app.srv

    @property
    def idle(self):
        """空闲退出控制器;骨架 ``idle=True`` 时已创建并绑定 srv。"""
        return self.app.idle

    def rows(self) -> list[dict]:
        return _read_rows(self.work.root)

    def run_render(self, bcc: bool = False) -> Path:
        return pipeline.render(pipeline.RenderRequest(work=self.work.root, bcc=bcc))

    def save_style(self, style: dict | None) -> dict:
        """保存页面传来的字幕样式;style 为空时只读当前生效样式。"""
        if style is None:
            return ass.read_style(self.work.root)
        return ass.save_style(self.work.root, style)

    def run_burn(self, ass_file: Path | None = None) -> Path:
        if not self.video:
            raise SystemExit("错误:找不到视频文件,无法烧录")
        if ass_file is None:
            ass = self.run_render()  # 烧录始终用 ass(ffmpeg 需要)
        else:
            # 文件选择器指定的字幕:.bcc 先转 .ass,再直接烧录
            ass = (
                _bcc2ass(ass_file, self.save_style(None))
                if ass_file.suffix.lower() == ".bcc"
                else ass_file
            )
        video = self.video
        masks = self.work.masks
        if masks.is_file():  # 与 home「烧录」一致:先打码再烧字幕
            from .mask import apply_masks

            out = self.work.product(video, ".masked.mp4")
            print(f"先应用打码:{masks} -> {out}")
            apply_masks(video, masks, out)
            video = out
        return pipeline.burn(video, ass)


def _render_page(p: Editor) -> str:
    return webapp.render_page(
        webassets.page("edit.html"),
        {
            # 只剩服务端必须注入的文本/属性;rows、样式、时长等走 GET /api/boot
            "@@TITLE@@": webapp.html_escape(p.work.name),
            "@@NOVID@@": "" if p.video else "hidden",
            "@@BURN@@": ("<button id=burn>烧录进视频</button>" if p.video else ""),
        },
    )


def editor(target: Path) -> None:
    """启动浏览器译文调整器。target = 工作目录或视频文件。"""
    target = Path(target)
    if target.is_file():
        target = workdir.WorkDir.of(target).root
    if not target.is_dir():
        raise SystemExit(f"错误:工作目录不存在:{target}")
    # 旧工作目录只有 segments.json:read_screens 会一次性迁移成 screens.json
    try:
        workdir.WorkDir.at(target).read_screens()
    except FileNotFoundError:
        raise SystemExit(f"错误:{target} 里没有 screens.json,先运行 extract")
    e = Editor(target)
    webapp.serve(e.app, "译文调整器:{url}(浏览器未自动打开时手动访问;关闭页面即退出)")
