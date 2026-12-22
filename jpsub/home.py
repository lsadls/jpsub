"""主页系统:浏览器总控台,选择视频/输入 sm 号后用按钮发起各种操作。

用法:`jpsub home`,模仿译文调整器的交互:
- 自动列出 output/ 下的视频与 <视频>.jpsub 工作目录(部分刷新,不整页重载);
- 输入 sm 号/URL 点「下载并翻译」后台跑完整流水线;
- 输入本地视频路径点「翻译」后台跑 run;
- 列表每行按钮:编辑(译文调整器)/ 打码(选取器)/ 烧录(--burn);
- 任务在后台子进程执行,页面轮询进度与完成状态。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from functools import partial
from pathlib import Path

from . import (
    ai,
    cli,
    download,
    handoff,
    pipeline,
    progress,
    settings,
    utils,
    webapp,
    webassets,
    workdir,
)
from .jobspec import JobSpec, debug_flag, field, flag, op_label

VID_EXTS = utils.VID_EXTS


# 子进程输出清洗:去掉 ANSI 转义序列(彩色/光标控制)与其他控制字符
_ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[\x00-\x08\x0b-\x1f]"
)


def _sanitize(line: str) -> str:
    return _ANSI_RE.sub("", line)


# ---- 日志摘要:日志只留决策与结果,长字段压成摘要(理由见 utils 日志段注释) ----


def _fmt_body(body) -> str:
    """POST 请求体压成一行 `k=v`:多行转 ⏎、超长值只记字数、容器记条数。"""
    if not body:
        return "-"
    out = []
    for k, v in body.items():
        if isinstance(v, (dict, list)):
            out.append(f"{k}=<{len(v)}项>")
        elif isinstance(v, str) and len(v) > 60:
            out.append(f"{k}=<{len(v)}字>")
        else:
            out.append(f"{k}={v}")
    return " ".join(out)


def _fmt_req(req) -> dict:
    """RunRequest 压成日志字段:只留非默认值(None/False/回调/默认值一律不记)。"""
    import dataclasses

    kv: dict = {}
    for name in ("extract", "translate", "render"):
        sub_req = getattr(req, name, None)
        if sub_req is None:
            continue
        # dataclass 默认值:没被显式改过就不进日志(否则一次运行几十个 k=v)。
        # 默认值可能是 field(default_factory=...)(读 .env),要真的算出来才能比。
        defaults = {}
        try:
            for f in dataclasses.fields(sub_req):
                if f.default is not dataclasses.MISSING:
                    defaults[f.name] = f.default
                elif f.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
                    try:
                        defaults[f.name] = f.default_factory()  # type: ignore[misc]
                    except Exception:  # noqa: BLE001, S110
                        pass
        except TypeError:  # 不是 dataclass(单测里的替身)
            defaults = {}
        for k, v in vars(sub_req).items():
            if v is None or v is False or callable(v) or k == "quiet":
                continue
            if k in defaults and defaults[k] == v:
                continue
            kv.setdefault(k, v)  # 同名字段(work/video)只记一次
    for name in ("burn", "batch", "open_editor"):
        if getattr(req, name, False):
            kv[name] = True
    return kv


def _fmt_argv(cmd: list[str]) -> str:
    """子进程命令压成一行:去掉解释器与 `-m jpsub.cli`,长值只记字数。"""
    args = [str(c) for c in cmd]
    while args and Path(args[0]).name.startswith("python"):
        args.pop(0)
    for i, a in enumerate(args):
        if a == "-m" and i + 1 < len(args) and args[i + 1] == "jpsub.cli":
            args = args[i + 2 :]
            break
    return " ".join(a if len(a) <= 60 else f"<{len(a)}字>" for a in args)


def _kill_tree(proc: subprocess.Popen) -> None:
    """终止进程及其全部子孙(下载任务会派生 yt-dlp/ffmpeg,只杀父进程会残留)。"""
    import os
    import signal

    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except ProcessLookupError, PermissionError, OSError:
        pass
    proc.wait(timeout=10)


# 任务标识用:子命令 → 操作名(任务显示为「视频名 操作」)
_OP = {
    "download": "下载",
    "run": "翻译",
    "extract": "抽帧",
    "render": "生成字幕",
    "translate": "续翻",
    "edit": "编辑",
    "mask": "打码",
    "maskapply": "打码应用",
    "burn": "烧录",
    "upload": "投稿",
    "proofread": "校对",
    "import": "导入字幕",
    "submerge": "合并字幕",
    "layout": "排版字幕",
    "convert": "转换字幕",
}


def _work_of_name(root: Path, name: str) -> Path:
    """按列表名找工作目录:<root>/<name>。

    name 来自浏览器 POST 体,必须限定为 root 的直接子目录:`..`/`../x`/绝对路径
    会让解析结果跑到 root 之外,而 `/del` 会 rmtree 这个结果 —— 等于远程删任意
    目录。含路径分隔符或解析后父目录不是 root 的一律拒绝(返回 root/name 这个
    不存在的路径,调用方的 is_dir()/is_file() 检查自然会失败)。

    归档条目的列表名是 `archive/<条目>`,只有这一种两级名字放行(父目录必须是
    root/archive)。
    """
    # 哨兵用含控制字符 \x01 的名字:浏览器提交的 JSON 里几乎不可能出现它,
    # 也绝不会撞上用户真实目录(之前用 ".invalid-name" 这种合法名,一旦该目录
    # 真实存在,`/del` 就能顺着它 rmtree)。不用 NUL:pathlib 对含 NUL 的路径
    # 调用 lstat 会直接抛 ValueError,反而把调用方炸掉。
    bad = root / ".\x01invalid"
    parts = Path(name).parts
    if (
        not name
        or name.startswith(("/", "\\"))
        or ".." in parts
        or len(parts) > 2
        or (len(parts) == 2 and parts[0] != workdir.ARCHIVE_DIR)
        or name.strip("/\\") == workdir.ARCHIVE_DIR  # 归档区本身不是条目
    ):
        return bad
    p = root / name
    try:
        parent = p.resolve().parent
        if parent not in (root.resolve(), root.resolve() / workdir.ARCHIVE_DIR):
            return bad
    except OSError:  # 符号链接环等
        return bad
    return p


def _glossary_count(text: str) -> int:
    """术语表有效条目数(排除空行与 # 注释)。"""
    return sum(
        1 for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")
    )


def _glossary_path(root: Path, scope: str, name: str) -> tuple[Path, str]:
    """术语表文件路径:global 为程序根 glossary.txt,work 为选中工作目录下的 glossary.txt。"""
    if scope == "work":
        if not name:
            return Path(), "请先在 ② 选中条目"
        return _work_of_name(root, name) / "glossary.txt", ""
    return settings.program_root() / "glossary.txt", ""


def _scan_output(root: Path) -> list[dict]:
    """扫描 output/,以工作目录为主条目。

    新布局:任意名目录,视频/ASS/info/cover 在目录内,内部文件在 .jpsub/ 下;
    根目录散视频作为本地视频条目列出。归档区 `output/archive/` 下的工作目录也
    列出,带 `archived` 标记与 `archive/<名>` 的列表名(主页折叠成一组)。
    """
    stems: dict[str, dict] = {}
    if not root.is_dir():
        return []
    for p in sorted(root.iterdir()):
        if p.name.startswith(("_", ".")):
            continue
        if p.is_dir():
            if p.name == workdir.ARCHIVE_DIR:
                continue  # 归档区单独扫,不当作条目
            if workdir.WorkDir.is_work(p):
                stems.setdefault(p.name, {"name": p.name})
        elif p.is_file() and p.suffix.lower() in VID_EXTS:
            d = stems.setdefault(p.stem, {"name": p.stem})  # 散视频条目
            d["legacy_video"] = True
    arch = root / workdir.ARCHIVE_DIR
    if arch.is_dir():
        for p in sorted(arch.iterdir()):
            if p.name.startswith(("_", ".")) or not p.is_dir():
                continue
            if workdir.WorkDir.is_work(p):
                stems.setdefault(
                    f"{workdir.ARCHIVE_DIR}/{p.name}",
                    {"name": p.name, "archived": True},
                )
    items = []
    for rel, d in stems.items():
        name = d["name"]
        work = _work_of_name(root, rel)
        video = workdir.WorkDir.at(work).video()
        d["video"] = video is not None
        d.setdefault("work", work.is_dir())
        d["crop"] = workdir.WorkDir.at(work).read_crop() if work.is_dir() else None
        d["ass"] = (work / (name + ".ass")).exists() or (
            rel == name and (root / (name + ".ass")).exists()
        )
        unt = 0
        if work.is_dir():
            wd = workdir.WorkDir.at(work)
            from .cache import TranslationCache

            try:
                segs = handoff.read_segments(wd.screens)
                cache = TranslationCache(wd.cache)
                unt = sum(
                    1
                    for s in segs
                    if s.text
                    and handoff.is_bad_tr(s.tr or "", s.text)
                    and cache.get(s.text) is None
                )
            except Exception:  # noqa: BLE001
                unt = 0
        d["unt"] = unt
        d["id"] = rel  # 列表名:活跃条目 = 目录名,归档条目 = archive/<目录名>
        items.append(d)
    items.sort(key=lambda d: d["name"])
    return items


def _scan_output_cached(home: Home) -> list[dict]:
    """带缓存的扫描:用轻量 mtime 签名判断目录树是否变化,未变直接复用上次结果,
    避免每 3 秒轮询都重读全部工作目录的 screens/cache 导致 /list 卡顿。"""
    root = home.root
    sig = []
    for base in (root, root / workdir.ARCHIVE_DIR):
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if p.name.startswith(("_", ".")):
                continue
            try:
                sig.append((p.name, p.stat().st_mtime))
            except OSError:
                continue
            if p.is_dir():
                for f in (
                    "screens.json",
                    "cache.json",
                    "crop.json",
                    workdir.HIDDEN_DIR + "/screens.json",
                    workdir.HIDDEN_DIR + "/cache.json",
                    workdir.HIDDEN_DIR + "/crop.json",
                ):
                    fp = p / f
                    if fp.exists():
                        try:
                            sig.append((f, fp.stat().st_mtime))
                        except OSError:
                            pass
    sig = tuple(sig)
    if home._scan_cache is not None and home._scan_sig == sig:
        return home._scan_cache
    items = _scan_output(root)
    home._scan_sig, home._scan_cache = sig, items
    return items


def _named_video(root: Path, name: str) -> Path | None:
    """按条目名找视频。"""
    return workdir.WorkDir.at(root / name).video()


def _on_error(req: webapp.Request, exc: Exception) -> None:
    """路由处理抛异常时的兜底:POST 回 JSON 错误(与改动前一致),GET 交给 stdlib。"""
    if req.http.command == "POST":
        req.send_json({"ok": False, "err": webapp.clean_text(exc)})
        return
    raise exc


def _post_ctx(req: webapp.Request):
    """POST 公共前置:JSON 体、jpsub 子命令前缀、自定义参数解析。"""
    import shlex

    body = req.json() if req.body else {}
    req.app._log("INFO", "主页", "op", path=req.raw, body=_fmt_body(body))
    exe = [sys.executable, "-m", "jpsub.cli"]

    def extra() -> list[str]:
        """自定义参数框:shlex 解析(支持引号),解析失败忽略。"""
        try:
            return shlex.split(str(body.get("extra", "")).strip())
        except ValueError:
            return []

    return body, exe, extra


def _routes(home: Home) -> list[webapp.Route]:
    """主页端点表:顺序与改动前的 if/elif 链一致。"""
    return [
        webapp.Route("GET", "/", _h_index),
        webapp.Route("GET", "/ping", _h_ping, prefix=True),
        webapp.Route("GET", "/api/boot", _h_boot),
        webapp.Route("GET", "/list", _h_list),
        webapp.Route("POST", "/upload-video", _h_upload_video, prefix=True),
        webapp.Route("GET", "/crop-meta?", _h_crop_meta, prefix=True),
        webapp.Route("GET", "/crop-frame?", _h_crop_frame, prefix=True),
        webapp.Route("GET", "/info?", _h_info, prefix=True),
        webapp.Route("GET", "/tags?", _h_tags, prefix=True),
        webapp.Route("GET", "/upload-meta?", _h_upload_meta, prefix=True),
        webapp.Route("GET", "/bili-cookie", _h_bili_cookie),
        webapp.Route("POST", "/login-cookie", _h_login_cookie),
        webapp.Route("GET", "/api-config", _h_api_config),
        webapp.Route("GET", "/usage", _h_usage),
        webapp.Route(
            "GET", "/glossary-candidates", _h_glossary_candidates, prefix=True
        ),
        webapp.Route("GET", "/glossary", _h_glossary, prefix=True),
        webapp.Route("POST", "/open", _h_open),
        webapp.Route("POST", "/del", _h_del),
        webapp.Route("POST", "/delvid", _h_delvid),
        webapp.Route("POST", "/archive", _h_archive),
        webapp.Route("POST", "/unarchive", _h_unarchive),
        webapp.Route("POST", "/kill", _h_kill),
        webapp.Route("POST", "/crop-save", _h_crop_save),
        webapp.Route("POST", "/info-save", _h_info_save),
        webapp.Route("POST", "/upload-prefix", _h_upload_prefix),
        webapp.Route("POST", "/upload", _h_upload),
        webapp.Route("POST", "/quit", _h_quit),
        webapp.Route("POST", "/script", _h_script),
        webapp.Route("POST", "/subtool", _h_subtool),
        webapp.Route("POST", "/api-config", _h_api_config_post),
        webapp.Route("POST", "/api-test", _h_api_test),
        webapp.Route("POST", "/glossary", _h_glossary_post),
        webapp.Route("POST", "/runcmd", _h_runcmd),
        *(webapp.Route("POST", f"/job/{a}", partial(_h_job, action=a)) for a in _JOBS),
    ]


def _h_index(req: webapp.Request) -> None:
    req.page(webassets.page("home.html"))  # 每次读盘:改模板刷新即生效


def _h_ping(req: webapp.Request) -> None:
    req.send_json({})


def _h_boot(req: webapp.Request) -> None:
    """GET:主页初始数据(工作目录、程序根、日志路径)。

    主页的页面正文是纯静态的(没有需要服务端注入的文本),这里只提供页面显示
    「在哪里干活」需要的信息,并作为前端拆文件后统一的初始化入口。
    """
    req.send_json(
        {
            "ok": True,
            "page": "home",
            "root": str(req.app.root),
            "cwd": str(Path.cwd()),
            # 主页「识别」下拉的初始值:.env 里配置的默认工作流
            "workflow": settings.WORKFLOW
            if settings.WORKFLOW in ("auto", "ocr", "vision")
            else "auto",
        }
    )


def _h_list(req: webapp.Request) -> None:
    req.send_json({"items": _scan_output_cached(req.app)})


def _h_upload_video(req: webapp.Request) -> None:
    # 原生文件对话框选中的视频上传到临时目录(同打码选图片机制)
    import tempfile

    name = Path(req.q("name", "").replace("\\", "/")).name
    if not name:
        req.send_json({"ok": False, "err": "缺少文件名"})
        return
    if Path(name).suffix.lower() not in VID_EXTS:
        req.send_json({"ok": False, "err": f"不是视频文件:{name}"})
        return
    import uuid

    d = Path(tempfile.gettempdir()) / "jpsub_home_vid"
    d.mkdir(exist_ok=True)
    # 带随机前缀:同名文件两次上传会互相覆盖,旧 path 指向的内容悄悄变了
    dst = d / f"{uuid.uuid4().hex[:8]}_{name}"
    try:
        n = int(req.header("Content-Length", 0))
        with open(dst, "wb") as fp:  # 分块写盘,不占内存
            rem = n
            while rem > 0:
                chunk = req.http.rfile.read(min(1 << 20, rem))
                if not chunk:
                    break
                fp.write(chunk)
                rem -= len(chunk)
        if rem > 0:  # 连接中途断了:半截文件不是视频,不能报成功
            dst.unlink(missing_ok=True)
            req.send_json({"ok": False, "err": f"上传不完整(还差 {rem} 字节),请重试"})
            return
        req.send_json({"ok": True, "path": str(dst)})
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})


def _h_crop_meta(req: webapp.Request) -> None:
    # 字幕区选择器元数据:视频尺寸/时长 + 已保存的 crop 参数

    name = req.q("name")
    work = _work_of_name(req.app.root, name)
    video = _named_video(req.app.root, name)
    if not name or video is None:
        req.send_json({"ok": False, "err": "该条目没有视频文件"})
        return
    from .frames import video_duration, video_size

    try:
        vw, vh = video_size(video)
        dur = video_duration(video)
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": f"读取视频信息失败:{e}"})
        return
    req.send_json(
        {
            "ok": True,
            "vw": vw,
            "vh": vh,
            "dur": dur,
            "crop": workdir.WorkDir.at(work).read_crop() if work.is_dir() else None,
        }
    )


def _h_crop_frame(req: webapp.Request) -> None:
    # 字幕区选择器取帧:ffmpeg 抽指定时刻整帧 JPEG

    name = req.q("name")
    video = _named_video(req.app.root, name)
    if video is None:
        req.error(404)
        return
    from .mask import frame_jpeg

    try:
        data = frame_jpeg(video, float(req.q("t", "0")))
    except Exception:  # noqa: BLE001
        req.error(500)
        return
    req.http.send_response(200)
    req.http.send_header("Content-Type", "image/jpeg")
    req.http.send_header("Content-Length", str(len(data)))
    req.http.end_headers()
    req.http.wfile.write(data)


def _h_info_save(req: webapp.Request) -> None:
    # 复制info 弹窗保存:只把「原简介」段与「标签」行过术语表(标题/原作者等源站原文
    # 不动),再原子写回工作目录 info.txt;替换后的文本回传前端覆盖 textarea,
    # 用户看得见改了什么(不静默改内容)

    body, _exe, _extra = _post_ctx(req)
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "工作目录不存在"})
        return
    raw = str(body.get("text", ""))
    text = download.glossary_sub_info(raw)
    fp = work / "info.txt"
    try:
        tmp = fp.with_name(fp.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(fp)
    except OSError as e:
        req.send_json({"ok": False, "err": webapp.short_err(e)})
        return
    req.send_json({"ok": True, "text": text, "replaced": text != raw})


def _h_info(req: webapp.Request) -> None:
    # 复制info:读工作目录 info.txt 原样返回给前端弹窗(含标签行)

    name = req.q("name")
    fp = _work_of_name(req.app.root, name) / "info.txt"
    if not name or not fp.is_file():
        req.send_json({"ok": False, "err": "工作目录没有 info.txt"})
        return
    req.send_json({"ok": True, "text": fp.read_text(encoding="utf-8")})


def _h_tags(req: webapp.Request) -> None:
    # 复制tag:解析 info.txt 的「标签:」行,返回 tag 列表

    name = req.q("name")
    fp = _work_of_name(req.app.root, name) / "info.txt"
    tags: list[str] = []
    if name and fp.is_file():
        for ln in fp.read_text(encoding="utf-8").splitlines():
            if ln.startswith("标签:"):
                tags = [
                    t.strip() for t in ln.partition("标签:")[2].split(",") if t.strip()
                ]
    req.send_json({"ok": True, "tags": tags})


def _h_upload_meta(req: webapp.Request) -> None:
    # 投稿确认表单预填:组装稿件元信息(标题走一次 AI 翻译)

    name = req.q("name")
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "工作目录不存在,先跑完流水线"})
        return
    rec = work / "upload.json"
    uploaded = None
    if rec.is_file():
        # 已投稿不拦弹窗:页面提示该条目投过,提交时再弹确认,确认后才带 force 重投
        try:
            uploaded = json.loads(rec.read_text(encoding="utf-8"))
        except json.JSONDecodeError, OSError:
            uploaded = {"bvid": "?"}
        if not isinstance(uploaded, dict):  # 内容被写坏也要让页面进确认流程
            uploaded = {"bvid": "?"}
    from .upload import build_meta, default_video, list_videos, load_prefix

    try:
        meta = build_meta(work)
        videos = list_videos(work)
        # 默认选中项由 upload.default_video 一处决定(打码版 > 原视频),页面不再自己排
        try:
            video = default_video(work).name
        except SystemExit:  # 只剩烧录/切片版:不替用户选,让下拉强制他挑
            video = ""
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})
        return
    req.send_json(
        {
            "ok": True,
            "prefix": load_prefix(),
            "videos": videos,
            "video": video,
            "uploaded": uploaded,
            **meta,
        }
    )


def _env_source() -> tuple[str, dict]:
    """当前生效配置及其来源:环境变量 > .env(显式传参只影响单次运行,不算常驻来源)。"""
    eff = ai.resolve_config()
    if os.environ.get("JPSUB_API_BASE") or os.environ.get("OPENAI_BASE_URL"):
        return "环境变量 JPSUB_API_*", eff
    return ".env", eff


def _h_bili_cookie(req: webapp.Request) -> None:
    # 登录弹窗预填:登录态只有一个量,存在程序目录 .env 的 BILI_COOKIE
    from . import upload

    req.send_json(
        {
            "ok": True,
            "cookie": upload.cookie_text(),
            "path": str(settings.env_path()),
        }
    )


def _h_login_cookie(req: webapp.Request) -> None:
    # 复用浏览器 cookie 登录:校验后写 .env 的 BILI_COOKIE(不落其他文件)
    body = req.json() if req.body else {}
    text = str(body.get("cookie", "")).strip()
    if not text:
        req.send_json({"ok": False, "err": "请粘贴 B 站 cookie(SESSDATA=...)"})
        return
    from . import bili_login, upload

    try:
        uname = upload.save_login(text)
    except bili_login.LoginError as e:
        req.send_json({"ok": False, "err": webapp.short_err(e)})
        return
    req.send_json({"ok": True, "uname": uname, "path": str(settings.env_path())})


def _h_api_config(req: webapp.Request) -> None:
    # 三组 AI 配置:全部存在程序目录 .env,AI_PROFILE 记当前组
    source, eff = _env_source()
    path = settings.env_path()
    req.send_json(
        {
            "ok": True,
            "profiles": settings.env_profiles(),
            "current": settings.current_profile(),
            "effective_base": eff["api_base"],
            "effective_model": eff["model"],
            "source": source,
            "path": str(path) if path.is_file() else "",
        }
    )


def _h_usage(req: webapp.Request) -> None:
    # 翻译用量统计(持久化在 data/usage.json)
    from . import aiassist

    req.send_json(
        {"ok": True, "text": aiassist.usage_summary()},
    )


def _h_glossary_candidates(req: webapp.Request) -> None:
    # 从选中工作目录的原文自动识别候选角色名

    name = req.q("name")
    wd = workdir.WorkDir.at(_work_of_name(req.app.root, name))
    from . import aiassist as _a

    try:
        segs = handoff.read_segments(wd.screens)
    except FileNotFoundError:
        req.send_json({"ok": False, "err": f"找不到 {wd.screens.name}"})
        return
    cands = _a.auto_name_candidates([x.text for x in segs if x.text])
    req.send_json({"ok": True, "candidates": cands})


def _h_glossary(req: webapp.Request) -> None:
    # 读取术语表(原文<Tab>译文 文本)

    fp, err = _glossary_path(req.app.root, req.q("scope", "global"), req.q("name"))
    if err:
        req.send_json({"ok": False, "err": err})
        return
    text = fp.read_text(encoding="utf-8") if fp.is_file() else ""
    req.send_json(
        {
            "ok": True,
            "path": str(fp),
            "text": text,
            "count": _glossary_count(text),
        },
    )


def jobs_snapshot(app) -> dict:
    """任务列表快照:顺手把已结束子进程的状态收口。

    以前由 ``GET /jobs`` 轮询时算;现在状态变化经 SSE 推送,快照也在这里生成,
    测试与前端都只认这一份数据结构。
    """
    for j in app.jobs:
        if j["proc"] is not None and j["st"] == "run" and j["proc"].poll() is not None:
            j["st"] = "done" if j["proc"].returncode == 0 else "fail"
            kv = {
                "st": j["st"],
                "code": j["proc"].returncode,
                "dur": f"{time.monotonic() - j.get('t0', time.monotonic()):.1f}s",
            }
            if j["st"] != "done":
                kv["tail"] = " | ".join(j.get("tail", [])[-5:])
            app._log(
                "INFO" if j["st"] == "done" else "ERROR",
                j.get("label") or j.get("desc") or "子进程",
                "exit",
                **kv,
            )
    return {
        "n": len(app.jobs),
        "jobs": [
            {
                "idx": i,
                "st": j["st"],
                "label": j["label"],
                "line": j["line"],
                "lines": j.get("lines", []) if j.get("show") else [],
            }
            for i, j in enumerate(app.jobs)
        ],
    }


def _h_open(req: webapp.Request) -> None:
    # 用系统文件管理器打开 output 目录(Windows/Linux/mac 兼容)
    import subprocess as sp

    if sys.platform == "win32":
        sp.Popen(["explorer", str(req.app.root)])
    elif sys.platform == "darwin":
        sp.Popen(["open", str(req.app.root)])
    else:
        sp.Popen(["xdg-open", str(req.app.root)])
    req.send_json({"ok": True})


def _h_del(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "工作目录不存在"})
        return
    import shutil

    shutil.rmtree(work)
    # 连带清理:根目录散落的同名视频文件,什么都不留(归档条目没有根目录散视频)
    if work.parent == req.app.root:
        for ext in VID_EXTS:
            v = req.app.root / (name + ext)
            if v.is_file():
                v.unlink()
    req.send_json({"ok": True})


def _h_archive(req: webapp.Request) -> None:
    """归档工作目录:删视频、保留其余文件、移到 output/archive/(前端已确认)。"""
    body, _exe, _extra = _post_ctx(req)
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "该条目还没有工作目录,先点「OCR」"})
        return
    wd = workdir.WorkDir.at(work)
    if wd.is_archived():
        req.send_json({"ok": False, "err": "该条目已在归档里"})
        return
    busy = _busy_for(req, work)
    if busy:
        req.send_json({"ok": False, "err": f"该条目还有任务在跑,先终止:{busy[0]}"})
        return
    try:
        removed = wd.archive()
    except (OSError, ValueError) as e:
        req.send_json({"ok": False, "err": webapp.clean_text(e)})
        return
    req.send_json({"ok": True, "n": len(removed)})


def _h_unarchive(req: webapp.Request) -> None:
    """反归档:把归档里的条目移回 output/(归档时删掉的视频不会回来)。"""
    body, _exe, _extra = _post_ctx(req)
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "归档里没有这个条目"})
        return
    try:
        back = workdir.WorkDir.at(work).unarchive()
    except (OSError, ValueError) as e:
        req.send_json({"ok": False, "err": webapp.clean_text(e)})
        return
    req.send_json({"ok": True, "name": back.name})


def _busy_for(req: webapp.Request, work: Path) -> list[str]:
    """还在跑/排队的任务里,参数指到这个工作目录的那些(归档前必须为空)。

    归档会把目录移走,运行中的任务写的还是旧路径:要么写进一个刚被重建的同名
    目录,要么把结果丢掉,所以先拦下来。任务参数在 spawn/_spawn_inline 里记进
    `argv`(内联任务只记它的工作目录或视频路径)。
    """
    target = str(work)
    out = []
    for j in req.app.jobs:
        if j.get("st") != "run":
            continue
        if any(
            str(a) == target or str(a).startswith(target + os.sep)
            for a in j.get("argv", [])
        ):
            out.append(str(j.get("label") or j.get("desc") or "任务"))
    return out


def _h_delvid(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    # 删除选定工作目录里的视频文件,保留字幕等其余文件
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "该条目还没有工作目录,先点「OCR」"})
        return
    entry = workdir.WorkDir.at(work).name  # 列表名可能是 archive/<名>,视频名按条目名拼
    n = 0
    for ext in VID_EXTS:
        v = work / (entry + ext)
        if v.is_file():
            v.unlink()
            n += 1
    if n == 0:
        req.send_json({"ok": False, "err": "没找到视频文件"})
        return
    req.send_json({"ok": True, "n": n})


def _h_kill(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    idx = int(body.get("idx", -1))
    if not 0 <= idx < len(req.app.jobs):
        req.send_json({"ok": False, "err": "请先在 ③ 选中任务"})
        return
    j = req.app.jobs[idx]
    if j["proc"] is None:  # 内联任务:排队/运行中打取消标记
        j["cancel"] = True
        req.send_json({"ok": True, "note": "将在下一个 OCR 阶段终止"})
        return
    if j["proc"].poll() is not None:
        req.send_json({"ok": False, "err": "该任务已结束"})
        return
    _kill_tree(j["proc"])  # 连 yt-dlp 等子孙进程一起终止
    req.send_json({"ok": True})


def _h_crop_save(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    # 保存/清除选中条目的字幕区参数(工作目录 crop.json)
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "该条目还没有工作目录,先点「OCR」"})
        return
    crop = body.get("crop")
    cf = workdir.WorkDir.at(work).crop_file
    if crop:
        cf.parent.mkdir(parents=True, exist_ok=True)
        cf.write_text(
            json.dumps({"crop": str(crop)}, ensure_ascii=False),
            encoding="utf-8",
        )
    elif cf.exists():
        cf.unlink()
    req.send_json({"ok": True})


def _h_upload_prefix(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    # 保存标题前缀:写回 .env 的 UPLOAD_PREFIX(重启后仍有效)
    from .upload import save_prefix

    try:
        save_prefix(str(body.get("prefix", "")))
    except OSError as e:  # .env 只读/磁盘满:写盘失败须报错,不能返回成功
        req.send_json({"ok": False, "err": f"写入 .env 失败:{webapp.short_err(e)}"})
        return
    req.send_json({"ok": True})


def _h_upload(req: webapp.Request) -> None:
    body, exe, _extra = _post_ctx(req)
    # 投稿:表单确认后的标题/简介/标签转成 upload 子命令后台执行
    name = str(body.get("name", "")).strip()
    work = _work_of_name(req.app.root, name)
    if not name or not work.is_dir():
        req.send_json({"ok": False, "err": "工作目录不存在"})
        return
    args = ["upload", str(work)]
    if body.get("video"):
        args += ["--video", str(body["video"])]
    if body.get("title"):
        args += ["--title", str(body["title"])]
    if "desc" in body:
        args += ["--desc", str(body.get("desc") or "")]
    if "tags" in body:
        args += ["--tags", str(body.get("tags") or "")]
    if "prefix" in body:
        args += ["--prefix", str(body.get("prefix") or "")]
    if body.get("tid"):
        args += ["--tid", str(int(body["tid"]))]
    if body.get("delay"):
        args += ["--delay", str(int(body["delay"]))]
    if body.get("force"):
        args += ["--force"]
    req.app.spawn(f"{name} 投稿", [*exe, *args], label=f"{name} 投稿")
    req.send_json({"ok": True})


def _h_quit(req: webapp.Request) -> None:
    """POST /quit {from:"button"|"pagehide"}:主页只在点按钮时退,关页始终不退。"""
    src = webapp.quit_source(req)
    if src is None:
        return
    req.send_json({"ok": True})
    if src == "pagehide":
        # 页面卸载 beacon:忽略,不因页面关闭而退出
        req.app._log("DEBUG", "主页", "pagehide")
        return
    # 网页「退出程序」按钮:延迟退出避免连接中断报错;先终止所有
    # 存活子进程(编辑/打码是独立子进程,不杀会残留),os._exit 连内联任务一起终止
    req.app.quitting = True

    def _quit_all():
        for j in req.app.jobs:
            if j["proc"] is not None and j["proc"].poll() is None:
                _kill_tree(j["proc"])
        req.app.srv.shutdown()
        req.app.srv.server_close()
        os._exit(0)

    threading.Timer(0.3, _quit_all).start()


def _h_script(req: webapp.Request) -> None:
    body, exe, _extra = _post_ctx(req)
    text = str(body.get("text", ""))
    if not text.strip():
        req.send_json({"ok": False, "err": "脚本为空"})
        return
    path = req.app.root / ".home-batch.txt"
    path.write_text(text, encoding="utf-8")
    req.app.spawn(
        "批量脚本",
        [*exe, "-s", str(path)],
        label="批量脚本",
        show=True,
    )
    req.send_json({"ok": True})


def _h_subtool(req: webapp.Request) -> None:
    body, exe, extra = _post_ctx(req)
    # 字幕文件工具:导入/合并/排版/转换(不吃选中条目的工作目录,
    # 除 import 需要 --work)
    from pathlib import Path as _P

    op = str(body.get("op", "")).strip()
    f = _P(str(body.get("file", "")).strip())
    if not op or not str(f):
        req.send_json({"ok": False, "err": "缺少 op 或文件路径"})
        return
    if not f.is_file():
        req.send_json({"ok": False, "err": f"文件不存在:{f}"})
        return
    if op == "import":
        work = _work_of_name(req.app.root, str(body.get("name", "")).strip())
        if not work.is_dir():
            req.send_json({"ok": False, "err": "请先在 ② 选中条目"})
            return
        argv = ["import", str(f), "--work", str(work), *extra()]
    elif op in ("submerge", "layout", "convert"):
        argv = [op, str(f), *extra()]
    else:
        req.send_json({"ok": False, "err": f"未知字幕操作:{op}"})
        return
    op_label = str(body.get("label", "")).strip() or _OP.get(op, op)
    req.app.spawn(
        f"{f.name} {op_label}",
        [*exe, *argv],
        label=f"{f.name} {op_label}",
        show=True,
    )
    req.send_json({"ok": True})


def _h_api_config_post(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    raw = body.get("profiles")
    current = body.get("current", settings.current_profile())
    profiles = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                slot = int(item.get("slot") or 0)
            except TypeError, ValueError:
                continue
            if 1 <= slot <= settings.AI_PROFILE_COUNT:
                profiles.append(
                    {
                        "slot": slot,
                        "api_base": str(item.get("api_base", "")).strip(),
                        "api_key": str(item.get("api_key", "")).strip(),
                        "model": str(item.get("model", "")).strip(),
                        "keep": bool(item.get("keep")),  # 页面没改密钥时回填原值
                    }
                )
    if not profiles:
        req.send_json({"ok": False, "err": "至少要有 1 组配置"})
        return
    try:
        current = int(current)
    except TypeError, ValueError:
        current = 1
    if not 1 <= current <= settings.AI_PROFILE_COUNT:
        req.send_json(
            {"ok": False, "err": f"当前组必须是 1~{settings.AI_PROFILE_COUNT}"}
        )
        return
    chosen = next((p for p in profiles if p["slot"] == current), None)
    if chosen is not None and not (chosen["api_base"] and chosen["model"]):
        req.send_json(
            {"ok": False, "err": f"第 {current} 组(当前组)的端点与模型不能为空"}
        )
        return
    try:
        settings.save_env_profiles(profiles, current)
    except OSError as e:
        req.send_json({"ok": False, "err": f"写入 .env 失败:{webapp.short_err(e)}"})
        return
    req.send_json({"ok": True, "current": current})


def _h_api_test(req: webapp.Request) -> None:
    """弹窗「测试连接」:按表单值发一次最小对话请求,失败原样返回可读错误。"""
    body, _exe, _extra = _post_ctx(req)
    cfg = {k: str(body.get(k, "")).strip() for k in ("api_base", "api_key", "model")}
    if not (cfg["api_base"] and cfg["api_key"] and cfg["model"]):
        req.send_json({"ok": False, "err": "端点/密钥/模型都要填"})
        return
    try:
        out = ai.chat(
            [{"role": "user", "content": "回复 OK"}],
            cfg,
            retries=1,
            quiet=True,
            timeout=12,
        )
    except Exception as e:  # noqa: BLE001
        req.send_json({"ok": False, "err": webapp.short_err(e)})
        return
    req.send_json({"ok": True, "msg": f"{cfg['model']} 返回 {out.strip()[:20]!r}"})


def _h_glossary_post(req: webapp.Request) -> None:
    body, _exe, _extra = _post_ctx(req)
    # 保存术语表:整段文本原子写盘
    fp, err = _glossary_path(
        req.app.root,
        str(body.get("scope", "global")).strip(),
        str(body.get("name", "")).strip(),
    )
    if err:
        req.send_json({"ok": False, "err": err})
        return
    text = str(body.get("text", ""))
    try:
        fp.parent.mkdir(parents=True, exist_ok=True)
        tmp = fp.with_name(fp.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(fp)
    except OSError as e:
        req.send_json({"ok": False, "err": webapp.short_err(e)})
        return
    req.send_json({"ok": True, "count": _glossary_count(text)})


def _h_runcmd(req: webapp.Request) -> None:
    body, exe, _extra = _post_ctx(req)
    # 一次性自定义命令:整条命令 = jpsub 子命令 + 参数
    import shlex as _shlex

    text = str(body.get("text", "")).strip()
    try:
        toks = _shlex.split(text)
    except ValueError as e:
        req.send_json({"ok": False, "err": f"命令解析失败:{e}"})
        return
    if not toks:
        req.send_json({"ok": False, "err": "命令为空"})
        return
    req.app.spawn(
        " ".join(toks[:2]),
        [*exe, *toks],
        label=" ".join(toks[:2]),
        show=True,  # 输出保留到任务输出区
    )
    req.send_json({"ok": True})


def _video_target(req: webapp.Request, body: dict) -> tuple[Path | None, str]:
    """① 下拉框(名称或路径)优先级高于 ② 选中条目。"""
    v = field(body, "path", 4096)
    name = field(body, "name", 200)
    p = Path(v) if v else None
    if p is not None and not p.is_file():
        # 下拉框里是条目名而不是路径
        name = v
        p = None
    if p is None:
        p = _named_video(req.app.root, name) if name else None
    return p, name


def _need_work(req: webapp.Request, body: dict) -> tuple[Path, str]:
    name = field(body, "name", 200)
    work = _work_of_name(req.app.root, name)
    if not work.is_dir():
        raise ValueError("请先在 ② 选中一个有工作目录的条目(先点「OCR」或「翻译」生成)")
    if workdir.WorkDir.at(work).is_archived():
        raise ValueError("该条目已归档,先「反归档」再操作")
    return work, name


def workflow_flag(body) -> list[str]:
    """① 的「识别」下拉 → 命令行开关:vision/ocr 只表达本次运行,auto 交给 .env 判定。"""
    wf = field(body, "workflow", 20)
    if wf == "vision":
        return ["--vision"]
    if wf == "ocr":
        return ["--no-vision"]
    if wf not in ("", "auto"):
        raise ValueError(f"未知的识别工作流:{wf}")
    return []


def long_flag(body) -> list[str]:
    """① 的「长文」下拉 → 命令行开关:1/0 显式开/关,auto 交给 .env 的 TAG_LONG 判定。"""
    v = field(body, "long", 10)
    if v == "1":
        return ["--long"]
    if v == "0":
        return ["--no-long"]
    if v not in ("", "auto"):
        raise ValueError(f"未知的长文取值:{v}")
    return []


def _job_download(req: webapp.Request, body, exe, extra) -> JobSpec:
    url = field(body, "url", 200)
    if not url:
        raise ValueError("请先在 ① 填写 sm 号或 URL")
    only = field(body, "only", 40)
    modes = {
        "": [],
        "download-only": ["--download-only"],
        "notrans": ["--notrans"],
        "burn": ["--burn"],
    }
    if only not in modes:
        raise ValueError(f"未知的下载方式:{only}")
    op = op_label(body, "download", _OP)
    argv = [
        *exe,
        "download",
        url,
        "-o",
        str(req.app.root),
        *workflow_flag(body),  # 下载后的识别也要跟 ① 的「识别」下拉一致
        *long_flag(body),
        *modes[only],
        *debug_flag(body),
        *extra(),
    ]
    return JobSpec(argv, desc=f"{url} {op}", label=f"{url} {op}")


def _job_video(req: webapp.Request, body, exe, extra, sub: str) -> JobSpec:
    """run/extract:进来一个视频,进程内跑(run 的 OCR 模型只加载一次,复用)。"""
    p, name = _video_target(req, body)
    if p is None:
        raise ValueError("请先在 ① 选择视频,或在 ② 选中条目")
    op = op_label(body, sub, _OP)
    argv = cli.prepare_run(
        [
            sub,
            str(p),
            *workflow_flag(body),
            *long_flag(body),
            *flag(body, "force"),
            *flag(body, "notrans"),
            *flag(body, "burn"),
            *debug_flag(body),
            *extra(),
        ]
    )
    # inline 任务名由 _spawn_inline 拼成 "<视频/目录名> <op>",这里只传 op 文本
    return JobSpec(argv, desc=f"{name or p.name} {op}", label=op, mode="inline")


def _job_work(req: webapp.Request, body, exe, extra, sub: str) -> JobSpec:
    """translate/render/edit/proofread:对工作目录操作。"""
    work, name = _need_work(req, body)
    op = op_label(body, sub, _OP)
    flags = [
        *flag(body, "force"),
        *(long_flag(body) if sub == "translate" else []),
        *debug_flag(body),
        *extra(),
    ]
    argv = [*exe, sub, str(work), *flags]
    kind = "launch" if sub == "edit" else "long"
    return JobSpec(argv, desc=f"{name} {op}", label=f"{name} {op}", kind=kind)


def _job_mask(req: webapp.Request, body, exe, extra, sub: str) -> JobSpec:
    """mask/maskapply/burn:对视频操作;烧录遇到打码清单时先打码再烧。"""
    video, name = _video_target(req, body)
    if video is None or not video.is_file():
        raise ValueError("请先在 ② 选中一个已下载视频的条目")
    work = _work_of_name(req.app.root, name)
    if sub == "burn" and workdir.WorkDir.of(work).masks.is_file():
        # 链式:工作目录里有打码清单 → 先打码再烧字幕(任务名点明,免得以为只烧录)
        pre = ["maskapply", str(video), "--burn"]
        op = f"{op_label(body, sub, _OP)}(先打码)"
    elif sub == "burn":
        pre = ["run", str(video), "--burn"]
        op = op_label(body, sub, _OP)
    else:
        pre = [sub, str(video)]
        op = op_label(body, sub, _OP)
    argv = [*exe, *pre, *debug_flag(body), *extra()]
    return JobSpec(argv, desc=f"{name} {op}", label=f"{name} {op}")


_JOBS: dict[str, object] = {
    "download": _job_download,
    "run": lambda req, body, exe, extra: _job_video(req, body, exe, extra, "run"),
    "extract": lambda req, body, exe, extra: _job_video(
        req, body, exe, extra, "extract"
    ),
    "translate": lambda req, body, exe, extra: _job_work(
        req, body, exe, extra, "translate"
    ),
    "render": lambda req, body, exe, extra: _job_work(req, body, exe, extra, "render"),
    "edit": lambda req, body, exe, extra: _job_work(req, body, exe, extra, "edit"),
    "proofread": lambda req, body, exe, extra: _job_work(
        req, body, exe, extra, "proofread"
    ),
    "mask": lambda req, body, exe, extra: _job_mask(req, body, exe, extra, "mask"),
    "maskapply": lambda req, body, exe, extra: _job_mask(
        req, body, exe, extra, "maskapply"
    ),
    "burn": lambda req, body, exe, extra: _job_mask(req, body, exe, extra, "burn"),
}


def _h_job(req: webapp.Request, action: str) -> None:
    """显式任务端点 ``POST /job/<action>``。

    请求体只有具名字段(``name``/``url``/``path``/``force``/``notrans``/``burn``/
    ``debug``/``extra``/``label``);不再有 ``sub`` + ``flags[]``。失败一律
    ``{"ok": false, "err": "<中文原因>"}``,成功 ``{"ok": true}``。
    """
    build = _JOBS.get(action)
    if build is None:
        req.send_json({"ok": False, "err": f"未知任务:{action}"})
        return
    body, exe, extra = _post_ctx(req)
    try:
        spec = build(req, body, exe, extra)
    except ValueError as e:
        req.send_json({"ok": False, "err": str(e)})
        return
    if spec.mode == "inline":
        req.app._spawn_inline(spec.argv, op=spec.label)
    else:
        req.app.spawn(
            spec.desc,
            spec.argv,
            label=spec.label,
            kind=spec.kind or "long",
        )
    req.send_json({"ok": True})


class Home:
    def __init__(self, root: Path):
        import contextlib
        import queue

        self.root = root
        self.jobs: list[dict] = []  # {proc|inline, desc, st, line}
        self._scan_sig = None  # output 扫描结果缓存:目录树未变时 /list 直接复用
        self._scan_cache: list[dict] | None = None
        home = self

        # ---- 操作/任务日志:写项目根 logs/home-YYYYMMDD.log(与 cwd 无关) ----
        # 一行一条 `时间 级别 [任务] 事件 k=v`(格式见 utils.home_log);逐帧进度
        # 只刷任务状态行、不落盘,否则一次 OCR 就是几千行。
        def _log(level: str, label: str, event: str = "", **kv) -> None:
            utils.home_log(level, label, event, **kv)

        _log("INFO", "主页", "start", root=root)
        self._log = _log  # 供退出等外部位置调用

        def _on_line(j: dict, line: str) -> None:
            j["line"] = line
            tail = j.setdefault("tail", [])
            tail.append(line)
            del tail[:-40]  # 失败时整块附进日志;正常运行不落盘
            if j.get("show"):
                # 页面输出区要完整(-s 脚本的进度行也算内容),先收再决定落不落盘
                lines = j.setdefault("lines", [])
                if line.startswith("[第 ") and lines and lines[-1].startswith("[第 "):
                    lines[-1] = line  # 翻译进度原地刷新,不刷屏
                else:
                    lines.append(line)
                    del lines[:-200]
            if progress.is_progress(line) or progress.is_noise(line):
                return  # 中间态进度/第三方噪音:只刷状态行
            _log("INFO", j.get("label") or "任务", "out", msg=line)

        # ---- 进程内任务队列:任务串行执行(OCR/翻译单实例,避免重复请求) ----
        def _refresh_queue() -> None:
            """排队中的内联任务标出等待状态:串行执行时排在后面的要等前一个跑完。"""
            for x in home.jobs:
                if x.get("inline") and x["st"] == "run" and x is not home._cur:
                    x["line"] = "排队中,等前一个任务结束"

        def _worker():
            while True:
                j, req = home._q.get()
                if j.get("cancel"):
                    j["st"] = "fail"
                    j["line"] = "已终止"
                    home._q.task_done()
                    continue
                home._cur = j
                _on_line(j, "运行中…")
                _refresh_queue()
                j["t0"] = time.monotonic()
                _log("INFO", j.get("label"), "start", **_fmt_req(req))
                try:
                    with (
                        contextlib.redirect_stdout(
                            progress.LineCapture(
                                lambda ln, j=j: _on_line(j, ln),
                                echo=sys.stdout,
                                guard=lambda j=j: not j.get("cancel"),
                            )
                        ),
                        contextlib.redirect_stderr(
                            progress.LineCapture(
                                lambda ln, j=j: _on_line(j, ln),
                                guard=lambda j=j: not j.get("cancel"),
                            )
                        ),  # tqdm 走 stderr
                    ):
                        pipeline.run(req)
                    j["st"] = "done"
                    j["line"] = "已完成"
                    _log(
                        "INFO",
                        j.get("label"),
                        "done",
                        dur=f"{time.monotonic() - j.get('t0', time.monotonic()):.1f}s",
                    )
                except SystemExit as e:
                    j["st"] = "fail"
                    j["line"] = str(e) or "失败"
                    _log(
                        "ERROR",
                        j.get("label"),
                        "fail",
                        err=j["line"],
                        dur=f"{time.monotonic() - j.get('t0', time.monotonic()):.1f}s",
                        tail=" | ".join(j.get("tail", [])[-5:]),
                    )
                except Exception as e:  # noqa: BLE001
                    j["st"] = "fail"
                    j["line"] = f"{e}"
                    # 只记首末帧,否则事后无从定位抛出点
                    tb = traceback.extract_tb(e.__traceback__)
                    where = (
                        f"{Path(tb[-1].filename).name}:{tb[-1].lineno}" if tb else ""
                    )
                    _log(
                        "ERROR",
                        j.get("label"),
                        "fail",
                        err=f"{type(e).__name__}: {e}",
                        at=where,
                        dur=f"{time.monotonic() - j.get('t0', time.monotonic()):.1f}s",
                        tail=" | ".join(j.get("tail", [])[-5:]),
                    )
                finally:
                    home._cur = None
                    home._q.task_done()

        self._q = queue.Queue()
        self._cur = None
        threading.Thread(target=_worker, daemon=True).start()

        def _spawn_inline(req: pipeline.RunRequest, op: str = "") -> None:
            tgt = req.extract.work or req.extract.video
            base = Path(tgt).name if tgt else "内联"
            if req.translate is not None and not req.translate.work:
                # 翻译请求统一带上已知的工作目录/视频,避免下游再推断(与旧行为一致)
                req.translate.work = req.extract.work
                req.translate.video = req.extract.video
            j = {
                "proc": None,
                "inline": True,
                "desc": "内联",
                "st": "run",
                "label": f"{base} {op}".strip(),
                # 队列空则马上开始,否则进去排队;worker 取到任务时统一改「运行中…」
                "line": "排队中,等前一个任务结束"
                if (home._cur is not None or home._q.qsize())
                else "启动中…",
                "show": False,
                "argv": [str(tgt)] if tgt else [],  # 归档前查有没有任务在写这个目录
            }

            def _prog(i: int, n: int) -> None:
                # OCR 逐帧进度直接写状态行(不进 home.log,否则每帧一行)
                j["line"] = f"OCR {i}/{n} 帧"

            req.extract.progress = _prog
            # 网页任务不开译文调整器:editor() 会阻塞到用户关窗,把唯一的任务线程锁死,
            # 之后点的任务永远停在排队(连点两个工作目录时尤其明显)
            req.open_editor = False
            home.jobs.append(j)
            home._q.put((j, req))

        def _pump(proc: subprocess.Popen, j: dict) -> None:
            """后台线程:读子进程输出,按 \r/\n 切行,保留最后一行作进度。

            show 任务(如 -s 脚本)额外保留最近 200 行供页面输出区显示。
            """
            import os as _os
            import re

            buf = b""
            fd = proc.stdout.fileno()
            while True:
                try:
                    chunk = _os.read(fd, 4096)  # 有数据就返回,不等凑满(实时进度)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                parts = re.split(rb"[\r\n]", buf)
                buf = parts[-1]
                for p in parts[:-1]:
                    line = _sanitize(p.decode("utf-8", "replace").strip())
                    if not line:
                        continue
                    j["line"] = line
                    tail = j.setdefault("tail", [])
                    tail.append(line)
                    del tail[:-40]  # 失败时整块附进日志;正常运行不落盘
                    if j.get("show"):
                        lines = j.setdefault("lines", [])
                        lines.append(line)
                        del lines[:-200]
                    if progress.is_progress(line) or progress.is_noise(line):
                        continue  # 中间态进度/第三方噪音:只刷状态行
                    _log(
                        "INFO",
                        j.get("label") or j.get("desc") or "子进程",
                        "out",
                        msg=line,
                    )

        # ---- 关闭主页页面不影响程序:仅网页「退出程序」按钮才终止 ----

        def spawn(
            desc: str,
            cmd: list[str],
            label: str = "",
            kind: str = "long",
            show: bool = False,
        ) -> int:
            """kind: long=长任务等退出; launch=启动型(编辑/打码,常驻),立即标完成。"""
            _log("INFO", label or desc, "spawn", kind=kind, cmd=_fmt_argv(cmd))
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=(
                    sys.platform != "win32"
                ),  # 独立进程组,终止时连子孙一起杀
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                if sys.platform == "win32"
                else 0,
            )
            j = {
                "proc": proc,
                "desc": desc,
                "st": "done" if kind == "launch" else "run",
                "label": label,
                "line": "已在浏览器打开" if kind == "launch" else "",
                "show": show,
                "argv": [str(a) for a in cmd],  # 归档前查有没有任务在写这个目录
                "t0": time.monotonic(),
            }
            home.jobs.append(j)
            threading.Thread(target=_pump, args=(proc, j), daemon=True).start()
            if kind == "launch":
                # 编辑/打码等窗口进程:只是主页启动的独立窗口,其退出不联动主页退出
                def _watch(p=proc):
                    code = p.wait()
                    j["st"] = "done" if code == 0 else "fail"
                    if code != 0 and not str(j.get("line", "")).strip():
                        j["line"] = f"异常退出(code={code})"
                    _log(
                        "DEBUG" if code == 0 else "WARN",
                        desc,
                        "exit",
                        code=code,
                        dur=f"{time.monotonic() - j.get('t0', time.monotonic()):.1f}s",
                    )

                threading.Thread(target=_watch, daemon=True).start()
            return len(home.jobs) - 1

        self.spawn = spawn
        self._spawn_inline = _spawn_inline

        self.app = webapp.App(
            self, _routes(self), ports=range(8790, 8800), on_error=_on_error
        )
        # 任务状态来自子进程 poll(),没有可挂的变化事件:有人订阅时每 0.4s
        # 算一次快照,内容变了才推(没人订阅时线程自己退出)
        self.app.hub.ticker("jobs", lambda: jobs_snapshot(self))

    @property
    def srv(self):
        """兼容既有调用点(退出流程、验收脚本)对 Home.srv 的访问。"""
        return self.app.srv


def home_page(root: Path | None = None) -> None:
    """启动浏览器主页。root = 产物根目录(默认 output/)。"""
    root = root or workdir.WorkDir.output_root().root
    root.mkdir(parents=True, exist_ok=True)
    utils.rotate_logs()  # 启动时整理 logs/:超限的日志留一份 .1,旧调试图按保留期删
    h = Home(root)

    def _on_exit() -> None:
        h._log("INFO", "主页", "exit")
        for j in h.jobs:  # home 退出时把还挂着的 edit/mask 等启动型子进程一并带走
            proc = j.get("proc")
            if proc and proc.poll() is None:
                try:
                    _kill_tree(proc)
                except Exception:  # noqa: BLE001, S110
                    pass

    webapp.serve(
        h.app,
        "jpsub 主页:{url}(浏览器未自动打开时手动访问;Ctrl+C 退出)",
        on_exit=_on_exit,
    )
