"""打码系统:鼠标框选时间轴区域 -> masks.json -> ffmpeg 应用马赛克/纯色/图片/静音。

masks.json 为 JSON 数组,每条:{"start","end","x","y","w","h","effect","vol"}
effect 可为: blur[:强度] / color:RRGGBB / 图片路径(png/jpg) / mute(仅音频)
vol 为该段音量倍率(默认 1 不处理;0=静音),起止时间内生效。坐标为原视频像素。

`jpsub mask --auto` 用肤色 + 像素分布判据自动检出实拍真人的肤色区域,结果写到
同目录的 masks.auto.json(不覆盖手工 masks.json),人工复核后再交给 maskapply。
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

from . import deman, settings, utils, webapp, webassets, workdir
from .frames import has_audio, video_duration, video_size
from .masks import MaskEntry, parse_masks, save_masks


def _upload_dir(work=None) -> Path:
    """上传图片目录:放工作目录 .jpsub/mask_img/,随条目长期保存。

    先前放全机共享的临时目录 + 进程内自增名:两个选取器同时上传都叫
    mask_img_1.png 会互相覆盖,系统清理 /tmp 后旧 masks.json 指向的图也没了。
    """
    d = (
        (work / ".jpsub" / "mask_img")
        if work is not None
        else (Path(tempfile.gettempdir()) / "jpsub_mask_img")
    )
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_filter(
    entries: list[MaskEntry], base: Path | None = None, *, has_audio: bool = True
) -> tuple[str, list[Path], str]:
    """生成 filter_complex 与按顺序追加的图片输入列表;图片相对路径基于 base。

    返回 (视频滤镜串, 图片列表, 音量滤镜串)。mute 条目无视频滤镜;
    vol!=1 的条目生成对应时间段的音量滤镜(顺序串联,重叠段倍率相乘)。"""
    chains: list[str] = []
    images: list[Path] = []
    achains: list[str] = []
    cur = "0:v"
    a_in = "0:a"
    base = base or Path.cwd()
    for m in entries:
        if m.vol != 1.0 and has_audio:
            a_out = f"a{len(achains)}"
            if len(achains) + 1 == sum(
                1 for x in entries if x.vol != 1.0 and has_audio
            ):
                a_out = "aout"  # 最后一级输出固定标签供 -map 使用
            achains.append(
                f"[{a_in}]volume={m.vol:g}:"
                f"enable='between(t,{m.start:g},{m.end:g})'[{a_out}]"
            )
            a_in = a_out
        if m.effect in ("mute", "cut"):  # 仅音频/裁剪条目,不生成视频滤镜
            continue
        i = len(chains)
        nxt = f"v{i + 1}"
        en = f"enable='between(t,{m.start:g},{m.end:g})'"
        eff = m.effect
        if eff == "blur" or eff.startswith("blur:"):
            # 强度同时控制扭曲与模糊:先用 swaprect 把区域内随机方块多次互换打乱(破坏轮廓,
            # 防止隔着模糊看形状),强度越高互换次数越多、信息丢失越多;再 boxblur 收尾。
            # 坐标/尺寸取偶数避免 yuv420p 色度对齐问题;种子取条目序号保证可复现。
            import random

            strength = int(eff.partition(":")[2] or 20)
            rng = random.Random(i)
            scramble: list[str] = []
            n_swap = max(3, min(60, int(m.w * m.h / 6000 * strength / 20)))
            for _ in range(n_swap):
                # 方块尺寸不得超过区域本身:超出 crop 的 swaprect 落不到目标区,
                # 上限压到 m.w-2/m.h-2 保证下面 x/y 的随机范围至少为 2,源和目标
                # 坐标才不会双双退化成 0(那样互换等于没操作,区域完全没被遮挡)
                sw = min(max(2, m.w - 2), rng.randrange(8, max(9, m.w // 2)) // 2 * 2)
                sh = min(max(2, m.h - 2), rng.randrange(8, max(9, m.h // 2)) // 2 * 2)
                xr, yr = max(1, m.w - sw), max(1, m.h - sh)
                x1 = rng.randrange(0, xr) // 2 * 2
                y1 = rng.randrange(0, yr) // 2 * 2
                x2 = rng.randrange(0, xr) // 2 * 2
                y2 = rng.randrange(0, yr) // 2 * 2
                if xr > 1:
                    # 源与目标重合时 swaprect 什么也不做;小区域里随机范围窄,
                    # 重合概率高,直接把目标挪开一档(偶数字节,保持色度对齐)
                    x2 = (x1 + 2) % (xr // 2 * 2 + 2) if x2 == x1 else x2
                if yr > 1 and x2 == x1:
                    y2 = (y1 + 2) % (yr // 2 * 2 + 2) if y2 == y1 else y2
                scramble.append(f"swaprect={sw}:{sh}:{x1}:{y1}:{x2}:{y2}")
            # boxblur=R:2:0:0 只模糊亮度通道(跳过色度,效果更好且不受色度限制);
            # luma radius 上限随区域尺寸变化(min(w,h)//2-1,实测),超出即
            # "Invalid luma_param radius" exit 234 让整条打码失败。
            # 区域太小时合法半径不足 2,改用纯色 drawbox 盖掉。
            radius = _clamp_strength(m.w, m.h, strength)
            if radius >= 2:
                scramble.append(f"boxblur={radius}:2:0:0")
            else:
                scramble.append(f"drawbox=x=0:y=0:w={m.w}:h={m.h}:color=black@1:t=fill")
            chains.append(
                f"[{cur}]split[sa{i}][sb{i}];"
                f"[sb{i}]crop={m.w}:{m.h}:{m.x}:{m.y},"
                + ",".join(scramble)
                + f"[bb{i}];"
                f"[sa{i}][bb{i}]overlay={m.x}:{m.y}:{en}[{nxt}]"
            )
        elif eff.startswith("color:"):
            rgb = eff.partition(":")[2].lstrip("#")
            chains.append(
                f"[{cur}]drawbox=x={m.x}:y={m.y}:w={m.w}:h={m.h}:"
                f"color=0x{rgb}@1:t=fill:{en}[{nxt}]"
            )
        else:
            img = Path(eff)
            if not img.is_absolute():
                img = base / img
            if not img.exists():
                raise SystemExit(f"错误:图片不存在:{img}")
            idx = 1 + len(images)
            images.append(img)
            chains.append(f"[{cur}][{idx}:v]overlay={m.x}:{m.y}:{en}[{nxt}]")
        cur = nxt
    return ";".join(chains), images, ";".join(achains)


def _cut_select(entries: list[MaskEntry]) -> tuple[str, str]:
    """effect='cut' 的条目 → (视频 select 串, 音频 select 串);剔除这些区间,保留其余。
    无裁剪条目时返回 ("", "")。select 表达式非 0 保留帧;区间允许重叠。"""
    cuts = [m for m in entries if m.effect == "cut"]
    if not cuts:
        return "", ""
    expr = "+".join(f"between(t,{m.start:g},{m.end:g})" for m in cuts)
    return (
        f"select='1-({expr})',setpts=N/FRAME_RATE/TB",
        f"aselect='1-({expr})',asetpts=N/SR/TB",
    )


def apply_masks(
    video: Path,
    masks_path: Path,
    output: Path,
    progress=None,
    span: tuple[float, float] | None = None,
) -> Path:
    """应用打码并剔除「裁掉」区间(effect=cut,若有);progress 回调用于网页显示进度。

    span=(start,end) 时只导出该时间段(打码滤镜仍按原视频时间轴生效)。"""
    entries = parse_masks(masks_path)
    if not entries:
        raise SystemExit(f"错误:{masks_path} 里没有打码条目")
    fc, images, afc = build_filter(
        entries, masks_path.parent, has_audio=has_audio(video)
    )
    n_vis = sum(1 for m in entries if m.effect not in ("mute", "cut"))
    # span 导出(片段)时不剔除 cut 区间——要导出的正是那一段
    v_sel, a_sel = ("", "") if span else _cut_select(entries)
    # 组装滤镜:打码视频链 → 剔除区间;音量链 → 剔除区间。裁切会改变时间轴,涉及其中的流必须重编码
    parts: list[str] = []
    v_map = "0:v"
    if fc:
        parts.append(f"{fc};[v{n_vis}]{v_sel}[vout]" if v_sel else fc)
        v_map = "[vout]" if v_sel else f"[v{n_vis}]"
    elif v_sel:
        parts.append(f"[0:v]{v_sel}[vout]")
        v_map = "[vout]"
    a_map = "0:a?"
    a_enc = None
    if afc:
        parts.append(f"{afc};[aout]{a_sel}[afinal]" if a_sel else afc)
        a_map, a_enc = ("[afinal]", "aac") if a_sel else ("[aout]", "aac")
    elif a_sel:
        parts.append(f"[0:a]{a_sel}[afinal]")
        a_map, a_enc = "[afinal]", "aac"
    cmd = [
        settings.binary("ffmpeg"),
        "-y",
        "-nostdin",
        "-threads",
        str(settings.ffmpeg_threads()),
        "-i",
        str(video),
    ]
    for img in images:
        cmd += ["-i", str(img)]
    if parts:
        cmd += ["-filter_complex", ";".join(parts)]
    cmd += ["-map", v_map, "-map", a_map]
    if v_map == "0:v" and not (afc or a_sel):
        cmd += ["-c:v", "copy"]  # 视频未经过任何滤镜,直拷
    if a_enc:
        cmd += ["-c:a", a_enc]
    elif a_map == "0:a?":
        cmd += ["-c:a", "copy"]
    output.parent.mkdir(parents=True, exist_ok=True)
    if span:
        # 输出选项式截取:滤镜里的 enable 仍按原时间轴,不受 -ss 影响
        cmd += ["-ss", f"{span[0]:.3f}", "-t", f"{max(0.01, span[1] - span[0]):.3f}"]
    cmd.append(str(output))
    print(f"应用 {len(entries)} 条打码:{video} -> {output}")
    if progress is None:
        subprocess.run(cmd, check=True)
    else:
        cmd += ["-progress", "pipe:1", "-nostats"]
        p = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,  # 失败时把末尾几行带给用户,DEVNULL 只剩退出码
            text=True,
            stdin=subprocess.DEVNULL,
        )
        cur: dict[str, str] = {}
        errbuf: list[str] = []

        def _drain_err() -> None:
            for eln in p.stderr:  # 单独线程读,避免管道写满阻塞 ffmpeg
                eln = eln.rstrip()
                if eln:
                    errbuf.append(eln)
                    del errbuf[:-20]

        threading.Thread(target=_drain_err, daemon=True).start()
        for ln in p.stdout:
            k, _, v = ln.strip().partition("=")
            if not _:
                continue
            cur[k] = v
            if k == "progress":  # 每块结尾键,此时该块信息齐全
                parts = [
                    f"{k2}={cur[k2]}"
                    for k2 in ("out_time", "fps", "speed")
                    if k2 in cur
                ]
                progress(" ".join(parts) if parts else ln.strip())
                cur = {}
        if p.wait() != 0:
            why = " | ".join(errbuf[-3:])
            utils.dbg(
                {
                    "stage": "mask",
                    "evt": "ffmpeg_error",
                    "returncode": p.returncode,
                    "stderr": why,
                }
            )
            raise RuntimeError(
                f"ffmpeg 失败(退出码 {p.returncode})"
                + (f":{why}" if why else "(原因见 logs/ 下按日期命名的 debug 日志)")
            )
    print(f"完成:{output}")
    return output


# ---------------------------------------------------------------- 选取器(浏览器)


class _Picker:
    def __init__(self, video: Path, masks_path: Path, work: workdir.WorkDir):
        self.video = video
        self.masks_path = masks_path
        # 备份统一落在工作目录的 .jpsub/backup/(与 edit 一致);工作目录由调用方
        # 显式给出(自定义 --masks 时备份跟着自定义路径,与改动前一致)
        self.work = work
        # 打开时的初始快照:还原改动(不选备份)时用
        self._initial = masks_path.read_bytes() if masks_path.is_file() else b""
        self.vw, self.vh = video_size(video)
        self.duration = video_duration(video)
        self.apply_msg = ""
        # 应用打码/导出片段进行中:两次 ffmpeg 写同一个输出会互相踩坏成品
        self.apply_lock = threading.Lock()
        self.apply_busy = False
        # 状态序号:页面靠它判断「有新状态」。只比较文本时,同段两次导出完成
        # 的文案完全相同,第二次会被当成"没变化"吞掉
        self.apply_seq = 0
        self.detect_seq = 0
        # 自动检测状态:后台线程写,经 SSE 的 detect 通道推给页面(见 _detect)
        self.detect_msg = ""
        self.detect_done = True
        self.detect_busy = False
        self.detect_items: list[dict] = []
        self._img_seq = 0
        self.app = webapp.App(self, _routes(self), ports=range(8765, 8775), idle=True)
        # 先推一帧初始状态:页面连上 SSE 就能拿到当前值(不等下一次变化)
        self._publish("apply", self.apply_payload())
        self._publish("detect", self.detect_payload())

    @property
    def srv(self):
        """HTTP 服务(``picker()`` 与验收脚本读它);实际由骨架持有。"""
        return self.app.srv

    @property
    def idle(self):
        """空闲退出(骨架创建);页面关闭/应用完成后触发关闭。"""
        return self.app.idle

    def entries(self) -> list[MaskEntry]:
        return parse_masks(self.masks_path) if self.masks_path.exists() else []

    def _save_upload(self, body: bytes, boundary: bytes) -> str:
        # 极简 multipart:取第一个二进制段;存临时目录,masks.json 记绝对路径
        parts = body.split(boundary)
        for part in parts:
            if b"Content-Type" not in part or b"filename" not in part:
                continue
            data = part.partition(b"\r\n\r\n")[2].rsplit(b"\r\n", 1)[0]
            ext = ".png" if b"png" in part[:200] else ".jpg"
            self._img_seq += 1
            fp = (
                _upload_dir(self.work.root)
                / f"mask_img_{self._img_seq}_{uuid.uuid4().hex[:8]}{ext}"
            )
            fp.write_bytes(data)
            return str(fp)
        # 不能让解析失败抛 SystemExit:它绕开 handler 的 except Exception,
        # 处理线程直接死、浏览器 fetch 等不到响应
        raise ValueError("上传的数据看不懂(不是标准 multipart),请重新选图片")

    def set_apply(self, text: str) -> None:
        """写应用打码状态(带序号)并推给页面。"""
        self.apply_msg = text
        self.apply_seq += 1
        self._publish("apply", self.apply_payload())

    def set_detect(self, text: str) -> None:
        """写自动检测状态(带序号)并推给页面。"""
        self.detect_msg = text
        self.detect_seq += 1
        self._publish("detect", self.detect_payload())

    def _publish(self, channel: str, payload: dict) -> None:
        app = getattr(self, "app", None)
        if app is not None:
            app.hub.publish(channel, payload)

    def apply_payload(self) -> dict:
        return {"seq": self.apply_seq, "msg": self.apply_msg, "busy": self.apply_busy}

    def detect_payload(self) -> dict:
        return {
            "seq": self.detect_seq,
            "msg": self.detect_msg,
            "busy": self.detect_busy,
            "done": self.detect_done,
            "items": self.detect_items,
        }

    def _apply(self):
        try:
            self.set_apply("应用打码中…")
            out = workdir.WorkDir.of(self.video).product(self.video, ".masked.mp4")
            apply_masks(
                self.video,
                self.masks_path,
                out,
                progress=lambda s: self.set_apply(f"应用打码中 {s}"),
            )
            self.set_apply(f"完成:{out},选择器即将退出")
            self._shutdown_soon()
        # apply_masks/build_filter 用 SystemExit 报配置与文件缺失,它继承
        # BaseException,只捕 Exception 会让后台线程悄无声息地死掉,页面永远停在
        # 「应用打码中…」且不退出
        except (SystemExit, Exception) as e:  # noqa: BLE001
            self.set_apply(f"失败:{e}")
        finally:
            self.apply_busy = False
            # busy 是在 set_apply 之后翻转的:再推一帧,页面才知道"结束了"
            self._publish("apply", self.apply_payload())

    def _cutclip(self, span: tuple[float, float]):
        """导出片段:当前生效时间段(start~end)打码后单独导出为短片段。"""
        try:
            self.set_apply("导出片段中…")
            import re as _re

            out = self.video.with_name(
                _re.sub(r"(\.[^.]+)$", r".cut\1", self.video.name)
            )
            apply_masks(
                self.video,
                self.masks_path,
                out,
                span=span,
                progress=lambda s: self.set_apply(f"导出片段中 {s}"),
            )
            self.set_apply(f"片段已导出:{out}({span[0]:g}~{span[1]:g}s)")
        except (SystemExit, Exception) as e:  # noqa: BLE001
            self.set_apply(f"失败:{e}")
        finally:
            self.apply_busy = False
            # busy 是在 set_apply 之后翻转的:再推一帧,页面才知道"结束了"
            self._publish("apply", self.apply_payload())

    def _detect(self, mode: str):
        """后台检测:auto=自动去人,sensitive=敏感词打码;结果并入列表供复核。

        不写盘、不覆盖既有条目:检出项只放进 ``detect_items``,由页面追加到
        ``masks``,最终仍由用户点「保存」落 ``masks.json``。
        """
        try:
            self.detect_items = []
            self.set_detect(_DETECT_MSG.get(mode, "检测中…"))
            if mode == "auto":
                entries = deman.detect_masks(self.video, show_progress=False)
            elif mode == "sensitive":
                # sensitive 已 import mask.frame_jpeg,模块级互相 import 会成环
                from . import sensitive as sens

                entries = parse_masks(
                    sens.detect(self.video, self.work.root, quiet=True)
                )
            else:
                self.set_detect(f"失败:未知检测模式:{mode}")
                return
            self.detect_items = [_entry_dict(m) for m in entries]
            self.set_detect(f"检出 {len(entries)} 条,已并入列表")
        except SystemExit as e:  # detect 里的配置错误(缺词表等)
            self.set_detect(f"失败:{e}")
        except Exception as e:  # noqa: BLE001
            self.set_detect(f"失败:{e}")
        finally:
            self.detect_done = True
            self.detect_busy = False
            self._publish("detect", self.detect_payload())

    def _shutdown_soon(self):
        """给页面留 3 秒拉取最终状态,然后关闭服务(jpsub mask 进程随之退出)。"""

        def _stop():
            self.srv.shutdown()
            self.srv.server_close()

        threading.Timer(3, _stop).start()


def _entry_dict(m: MaskEntry) -> dict:
    """条目 -> 与 masks.json 同构的 dict(页面初始数据与 detect 推送共用口径)。"""
    return {
        "start": m.start,
        "end": m.end,
        "x": m.x,
        "y": m.y,
        "w": m.w,
        "h": m.h,
        "effect": m.effect,
        "vol": m.vol,
    }


def _render_page(p: _Picker) -> str:
    return webapp.render_page(
        webassets.page("mask.html"),
        {
            # 只剩服务端必须注入的文本;尺寸/时长/条目走 GET /api/boot(见 _h_boot)
            "@@TITLE@@": webapp.html_escape(p.video.name),
            "@@DURF@@": fmt_t(p.duration),
            "@@DUR@@": f"{p.duration:.3f}",
        },
    )


# ---------------------------------------------------------------- 路由表
# 每个端点一个模块级处理函数;路径/顺序与旧 do_GET/do_POST 的 if/elif 链一致。
# 未命中由 webapp.App 统一回 404,故不再有兜底分支。


def _h_index(req: webapp.Request) -> None:
    try:
        req.app.entries()  # 坏的 masks.json 要在这里就暴露,而不是让页面拿到空列表
        req.page(_render_page(req.app))
    except Exception as e:  # noqa: BLE001  masks.json 半截/手改坏
        req.page(webapp.broken_page(req.app.masks_path, e, kind="masks"))


def _h_video(req: webapp.Request) -> None:
    req.video(req.app.video)


def _h_backups_get(req: webapp.Request) -> None:
    """GET:历史备份列表(前端 loadBks 用 GET)。"""
    req.send_json({"ok": True, "names": req.app.work.backup_names("masks.json")})


def _h_frame(req: webapp.Request) -> None:
    try:
        data = frame_jpeg(req.app.video, float(req.q("t", "0")))
    except subprocess.CalledProcessError:
        req.error(500)
        return
    req.bytes(data, "image/jpeg")


def _h_img(req: webapp.Request) -> None:
    name = Path(req.q("name", "")).name
    # 上传图现在存工作目录 .jpsub/mask_img/;旧 masks.json 里的 /tmp 路径仍兜底
    fp = _upload_dir(req.app.work.root) / name
    if not name or not fp.is_file():
        fp = _upload_dir() / name
    if not name or not fp.is_file():
        req.error(404)
        return
    ctype = "image/png" if fp.suffix.lower() == ".png" else "image/jpeg"
    req.bytes(fp.read_bytes(), ctype)


# 检测模式 -> 进行中文案(端点预置与线程体共用,避免出现第三种文案)
_DETECT_MSG = {"auto": "自动去人检测中…", "sensitive": "敏感词打码检测中…"}


def _h_ping(req: webapp.Request) -> None:
    """GET:页面用来判断「程序还在不在」(SSE 断线后探活)。"""
    req.send_json({"ok": True})


def _h_boot(req: webapp.Request) -> None:
    """GET:页面初始数据(尺寸/时长/条目)。

    以前这些值内联在页面模板里(``@@MASKS@@`` 之类),前端拆成静态文件后没有按请求
    替换的位置,改为一次 JSON 请求:数据不再进入 HTML/JS 文本,也就不存在「条目里
    出现 </script> 把脚本提前闭合」的问题。
    """
    p = req.app
    try:
        masks = [_entry_dict(m) for m in p.entries()]
    except Exception as e:  # noqa: BLE001  数据文件半截/手改坏
        req.send_json(
            {
                "ok": False,
                "err": webapp.data_error(
                    "masks.json", e, hint="可从工作目录的 .jpsub/backup/ 恢复"
                ),
            }
        )
        return
    req.send_json(
        {
            "ok": True,
            "page": "mask",
            "w": p.vw,
            "h": p.vh,
            "dur": p.duration,
            "masks": masks,
            "title": p.video.name,
        }
    )


def _h_detect(req: webapp.Request) -> None:
    try:
        body = json.loads(req.body) if req.body else {}
    except ValueError:
        req.send_json({"ok": False, "err": "请求体不是合法 JSON"})
        return
    mode = str(body.get("mode", "")) if isinstance(body, dict) else ""
    if mode not in _DETECT_MSG:
        req.send_json({"ok": False, "err": f"未知检测模式:{mode}"})
        return
    if req.app.detect_busy:
        req.send_json({"ok": False, "err": "已有检测进行中"})
        return
    req.app.detect_busy = True
    req.app.detect_done = False
    req.app.detect_items = []
    # 线程体第一行之前也可能被轮询到,故预置与 mode 对应的文案(不用笼统的「检测中」)
    req.app.detect_msg = _DETECT_MSG[mode]
    threading.Thread(target=req.app._detect, args=(mode,), daemon=True).start()
    req.send_json({"ok": True})


def _h_exists(req: webapp.Request) -> None:
    # 必须与 _apply 用同一个路径来源:产物落在工作目录(WorkDir.of),不是视频旁。
    # 两边写法不一致时前端覆盖确认永远查不到真实产物 → 用户点「应用」直接覆盖旧成品。
    out = workdir.WorkDir.of(req.app.video).product(req.app.video, ".masked.mp4")
    req.send_json({"exists": out.exists()})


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


def _clamp_strength(w: int, h: int, strength: int) -> int:
    """把模糊强度钳到该区域真正生效的上限,存值即效果。

    boxblur 的 luma 半径唯一约束是 <= min(w,h)//2-1(逐尺寸实测:20→9、40→19、
    100→49、200→99、400→199),超过即 "Invalid luma_param radius" exit 234。
    小区域设大强度实际只按尺寸上限生效;存钳后的值,保存的就是实际用的。
    """
    return max(1, min(strength, min(w, h) // 2 - 1))


def _clamp_blur(m: dict) -> str:
    """effect 为 blur/blur:N 时按区域尺寸钳制强度;其它效果原样返回。"""
    eff = str(m["effect"])
    if eff != "blur" and not eff.startswith("blur:"):
        return eff
    raw = eff.partition(":")[2]
    # 非数字/负数/0 一律按默认强度记:0 与负数会让 build_filter 走 drawbox 分支,
    # 存下来就变成「界面写 0 实际涂黑」,与用户意图不符
    strength = int(raw) if raw.isdigit() and int(raw) > 0 else 20
    return f"blur:{_clamp_strength(int(m['w']), int(m['h']), strength)}"


def _clean_items(items: list[dict], dur: float, vw: int, vh: int) -> list[MaskEntry]:
    """校验/夹取页面提交的条目。

    start>=end 时 ffmpeg 的 ``between(t,20,5)`` 恒为假:打码会「应用成功、成品
    一处没打」,所以直接拒绝并指出第几条;结束时间超过片长、框超出画面是拖框常态,
    夹取即可。
    """
    out: list[MaskEntry] = []
    for i, m in enumerate(items, 1):
        try:
            start = float(m["start"])
            end = float(m["end"])
            x, y = int(m["x"]), int(m["y"])
            w, h = int(m["w"]), int(m["h"])
            vol = float(m.get("vol", 1.0))
            eff = _clamp_blur(m)  # effect 也在一起校验:缺字段要报第几条,不是 500
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"第 {i} 条格式不对:{e}") from None
        if math.isnan(start) or math.isnan(end):  # NaN
            raise ValueError(f"第 {i} 条时间不是有效数字")
        start = max(0.0, start)
        if dur > 0:
            start = min(start, dur)
            end = min(end, dur)
        if end - start < 0.05:
            raise ValueError(f"第 {i} 条结束时间必须大于开始时间({start:g}~{end:g}s)")
        if eff not in ("cut", "mute"):  # 仅音频/裁剪条目无画面区域
            if w <= 0 or h <= 0:
                raise ValueError(f"第 {i} 条打码区域的宽高必须大于 0")
            x = max(0, min(x, max(0, vw - 1)))
            y = max(0, min(y, max(0, vh - 1)))
            if vw > 0:
                w = min(w, vw - x)
            if vh > 0:
                h = min(h, vh - y)
        if math.isnan(vol):  # NaN:min/max 会把它变成 2.0,静默加倍音量
            raise ValueError(f"第 {i} 条音量不是有效数字")
        out.append(MaskEntry(start, end, x, y, w, h, eff, max(0.0, min(2.0, vol))))
    return out


def _h_save(req: webapp.Request) -> None:
    data = json.loads(req.body)
    try:
        items = _clean_items(
            data.get("items") or [], req.app.duration, req.app.vw, req.app.vh
        )
    except ValueError as e:
        req.send_json({"ok": False, "err": webapp.short_err(e)})
        return
    if not data.get("auto"):  # 自动保存只落盘,不建备份
        req.app.work.backup(
            req.app.masks_path,
            name=str(data.get("name", "") or ""),
        )
    save_masks(items, req.app.masks_path)
    warn = ""
    # 没有音轨时音量链不生成:条目照存但不生效,必须说清楚(否则以为已消音)
    if (
        items
        and not has_audio(req.app.video)
        and any(m.effect == "mute" or m.vol != 1.0 for m in items)
    ):
        warn = "这个视频没有音轨:静音/音量条目不会生效"
    req.send_json({"ok": True, "warn": warn} if warn else {"ok": True})


def _h_restore(req: webapp.Request) -> None:
    try:
        name = ""
        try:
            name = str(json.loads(req.body).get("name", "") or "").strip()
        except Exception:  # noqa: BLE001, S110
            pass
        if name:
            src = req.app.work.backup_src(name, "masks.json")
            if not src.is_file():
                raise FileNotFoundError(f"找不到备份:{src}")

            req.app.work.backup(req.app.masks_path)  # 还原前备份当前状态
            req.app.masks_path.write_bytes(src.read_bytes())
        else:  # 不选备份:还原到打开选取器时的状态
            if req.app._initial:
                req.app.masks_path.write_bytes(req.app._initial)
            elif req.app.masks_path.exists():
                req.app.masks_path.unlink()
        req.send_json({"ok": True})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_upload(req: webapp.Request) -> None:
    ctype = req.header("Content-Type")
    if "boundary=" not in ctype:
        req.error(400)
        return
    # 手动解析 multipart(只取第一个文件部分)
    boundary = ctype.partition("boundary=")[2].encode()
    # 带 ok 字段:前端统一按 {ok, name|err} 判断,缺 ok 会被当成失败
    req.send_json({"ok": True, "name": req.app._save_upload(req.body, boundary)})


def _h_apply(req: webapp.Request) -> None:
    with req.app.apply_lock:
        if req.app.apply_busy:
            req.send_json({"ok": False, "err": "正在应用打码,请等它完成"})
            return
        req.app.apply_busy = True
    threading.Thread(target=req.app._apply, daemon=True).start()
    req.send_json({"ok": True})


def _h_cutclip(req: webapp.Request) -> None:
    b2 = json.loads(req.body or b"{}")
    try:
        span = (float(b2["start"]), float(b2["end"]))
    except KeyError, TypeError, ValueError:
        req.send_json({"ok": False, "err": "缺少片段起止时间"})
        return
    if not 0 <= span[0] < span[1]:
        req.send_json({"ok": False, "err": "片段开始时间必须早于结束时间"})
        return
    if req.app.duration > 0:  # 超出片长时 ffmpeg 产出 0 帧却仍报成功
        span = (min(span[0], req.app.duration), min(span[1], req.app.duration))
    if span[1] - span[0] < 0.05:
        req.send_json({"ok": False, "err": "片段太短(至少 0.05 秒)"})
        return
    with req.app.apply_lock:
        if req.app.apply_busy:
            req.send_json({"ok": False, "err": "正在应用打码,请等它完成"})
            return
        req.app.apply_busy = True
    threading.Thread(target=req.app._cutclip, args=(span,), daemon=True).start()
    req.send_json({"ok": True})


def _routes(picker: _Picker) -> list[webapp.Route]:
    """端点表(顺序与旧 if/elif 链一致);``picker`` 即 ``req.app``。"""
    return [
        webapp.Route("GET", "/", _h_index),
        webapp.Route("GET", "/video", _h_video),
        webapp.Route("GET", "/backups", _h_backups_get),
        webapp.Route("GET", "/frame?", _h_frame, prefix=True),
        webapp.Route("GET", "/img?", _h_img, prefix=True),
        webapp.Route("GET", "/ping", _h_ping),
        webapp.Route("GET", "/api/boot", _h_boot),
        webapp.Route("GET", "/exists", _h_exists),
        webapp.Route("POST", "/quit", _h_quit),
        webapp.Route("POST", "/save", _h_save),
        webapp.Route("POST", "/restore", _h_restore),
        webapp.Route("POST", "/upload", _h_upload),
        webapp.Route("POST", "/detect", _h_detect),
        webapp.Route("POST", "/apply", _h_apply),
        webapp.Route("POST", "/cutclip", _h_cutclip),
    ]


def fmt_t(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def frame_jpeg(video: Path, t: float) -> bytes:
    """抓取指定时刻帧,返回 JPEG 字节(不经临时文件)。"""
    r = subprocess.run(
        [
            settings.binary("ffmpeg"),
            "-ss",
            f"{t:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-f",
            "mjpeg",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    return r.stdout


def picker(video: Path, masks_path: Path | None = None) -> None:
    """启动浏览器框选取景器;masks.json 默认在视频工作目录的 .jpsub/ 下。"""
    if not video.exists():
        raise SystemExit(f"错误:视频不存在:{video}")
    if masks_path:
        work = workdir.WorkDir.of_masks(masks_path)  # 自定义路径:备份跟着它
    else:
        work = workdir.WorkDir.of(video)
        masks_path = work.masks
    masks_path.parent.mkdir(parents=True, exist_ok=True)
    p = _Picker(video, masks_path, work)
    webapp.serve(
        p.app,
        "打码选取器:{url}(浏览器未自动打开时手动访问;关闭页面即退出;应用打码完成后自动退出)",
    )
