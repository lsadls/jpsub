"""B 站投稿:工作目录成品(打码视频>原视频)+ AI 翻译标题 → 提交 B 站(jpsub/bili.py,自 biliup 裁剪的 vendored 实现)。

登录:复用浏览器里已登录的 cookie(实现见 jpsub/bili_login.py,不扫码、不依赖 biliup-rs)。
真源是 `.env` 的 `BILI_COOKIE`(一个量),`jpsub upload --login` 与主页「登录B站」都写它;
投稿前 `sync_cookie_file()` 把它派生成 bili.py 需要的 cookies.json(settings.BILIUP_COOKIE)。

产物:BV 号写回工作目录 upload.json({bvid, aid, time}),重复投稿先查此文件拦截。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import settings, utils, workdir
from .bili import BiliBili, Data


def upload_json(work: Path) -> Path:
    """工作目录 upload.json 路径(投稿记录)。"""
    return work / "upload.json"


def cookie_path() -> Path:
    """派生 cookies.json 的路径:相对路径按程序根解析(默认 data/cookies.json),绝对/`~` 原样展开。

    真源是 `.env` 的 `BILI_COOKIE`;这个文件只是 `bili.py` 需要文件入参时的派生物。"""
    p = Path(settings.BILIUP_COOKIE).expanduser()
    return p if p.is_absolute() else settings.program_root() / p


def cookie_text() -> str:
    """当前登录 cookie 文本(.env 的 BILI_COOKIE),未配置返回空串。"""
    return str(getattr(settings, "BILI_COOKIE", "") or "").strip()


def sync_cookie_file() -> Path | None:
    """把 .env 的 BILI_COOKIE 落成 cookies.json(bili.py 的入参);没配返回 None。"""
    from . import bili_login

    cookies = bili_login.parse_cookie_string(cookie_text())
    if not cookies:
        return None
    return bili_login.save_cookies(cookie_path(), cookies)


def save_login(text: str) -> str:
    """校验 cookie 并保存:写 .env 的 BILI_COOKIE,同时派生 cookies.json。返回用户名。"""
    from . import bili_login

    cookies, uname = bili_login.check(text)
    settings.set_bili_cookie(text)
    bili_login.save_cookies(cookie_path(), cookies)
    print(f"登录成功{(':' + uname) if uname else ''} -> {settings.env_path()}", flush=True)
    return uname


def read_info(work: Path) -> dict:
    """解析工作目录 info.txt:首行 URL、原标题/原作者/投稿时间、多行原简介、标签。

    原简介从「原简介:」起(含同行内容)连续收集到「标签:」行前,保留换行。"""
    f = work / "info.txt"
    out = {"url": "", "title": "", "uploader": "", "date": "", "desc": "", "tags": ""}
    if not f.is_file():
        return out
    lines = f.read_text(encoding="utf-8").splitlines()
    if lines:
        out["url"] = lines[0].strip()
    desc: list[str] = []
    in_desc = False
    for ln in lines[1:]:
        if ln.startswith("标签:"):
            out["tags"] = ln.partition("标签:")[2].strip()
            in_desc = False
        elif ln.startswith("原标题:"):
            out["title"] = ln.partition("原标题:")[2].strip()
        elif ln.startswith("原作者:"):
            out["uploader"] = ln.partition("原作者:")[2].strip()
        elif ln.startswith("投稿时间:"):
            out["date"] = ln.partition("投稿时间:")[2].strip()
        elif ln.startswith("原简介:"):
            desc.append(ln.partition("原简介:")[2].strip())
            in_desc = True
        elif in_desc:
            desc.append(ln)
    out["desc"] = "\n".join(desc).strip()
    return out


def pick_tags(info_tags: str) -> list[str]:
    """投稿标签:直接用 info.txt 标签行;为空回退 settings.UPLOAD_TAGS。"""
    tags = [t.strip() for t in info_tags.split(",") if t.strip()]
    if tags:
        return tags
    return [x.strip() for x in str(settings.UPLOAD_TAGS or "").split(",") if x.strip()]


def load_prefix() -> str:
    """标题前缀(`settings.UPLOAD_PREFIX`,真源是 `.env`,网页「保存前缀」写回那里)。"""
    return str(getattr(settings, "UPLOAD_PREFIX", "") or "")


def save_prefix(text: str) -> Path:
    """保存标题前缀:写回 `.env` 的 `UPLOAD_PREFIX` 并立即生效,重启后仍在。

    走 `settings.save_env_values`(与 `set_bili_cookie` 同一套写回逻辑),它保留 .env
    其余行、缩进与行尾注释;只改运行时变量的话,页面标的「保存后长期有效」在重启后失效。
    """
    one_line = " ".join(str(text).split())
    p = settings.save_env_values(
        {"UPLOAD_PREFIX": one_line},
        order=["UPLOAD_PREFIX"],
        hints={"UPLOAD_PREFIX": '  # 投稿标题前缀(如 "[搬运] "),主页「保存前缀」写入这里'},
    )
    settings.UPLOAD_PREFIX = one_line
    return p


def build_meta(work: Path) -> dict:
    """组装稿件元信息(主页确认表单预填用):{title, desc, tags, tid, delay}。

    标题默认 info.txt 原标题(不翻译,由用户在弹窗里填);简介 = 原标题/原作者/
    投稿时间/原视频 URL + 多行原简介(网盘行下载时已剔除) + 末尾一行「标签: ...」;
    标签字段(投稿 tag)直接用 info 标签行。"""
    info = read_info(work)
    desc = info["desc"]
    head = "\n".join(
        x
        for x in (
            f"原标题:{info['title']}",
            f"原作者:{info['uploader']}",
            f"投稿时间:{info['date']}",
            f"原视频:{info['url']}",
        )
        if x.partition(":")[2]
    )
    if head and desc:
        desc = f"{head}\n\n{desc}"
    elif head:
        desc = head
    # 简介末尾附一行标签:info.txt 的「标签:」是元数据(投稿 tag 另有 set_tag 字段),
    # 但原站简介里通常也列着标签,照着带上;没有标签就不留空行
    if info["tags"]:
        tags_line = f"标签: {info['tags']}"
        desc = f"{desc}\n\n{tags_line}" if desc else tags_line
    return {
        "title": info["title"] or "",
        "orig_title": info["title"],
        "desc": desc,
        "tags": ", ".join(pick_tags(info["tags"])),
        "tid": settings.UPLOAD_TID,
        "delay": settings.UPLOAD_DELAY,
        "source": info["url"],
    }


def _find_upload_video(work: Path) -> Path:
    """定位投稿成品:打码视频(*.masked.mp4/mkv/webm) > 原视频。"""
    masked = [
        p
        for ext in utils.VID_EXTS
        for p in sorted(work.glob(f"*masked{ext}"))
    ]
    if masked:
        return masked[0]
    v = workdir.WorkDir.at(work).video()
    if v is None:
        raise SystemExit(f"错误:{work} 里没有视频文件")
    return v


def login(text: str | None = None) -> None:
    """B 站登录:复用浏览器里已登录的 cookie,校验后写 .env 的 BILI_COOKIE。

    text 为空时从 stdin 读(方便 `pbpaste | jpsub upload --login --cookie -`)。
    不扫码,也不依赖已归档的 biliup-rs。
    """
    import sys

    from . import bili_login

    if text is None:
        text = sys.stdin.read()
    try:
        save_login(text)
    except bili_login.LoginError as e:
        raise SystemExit(f"登录失败:{e}") from e


def upload(
    work: Path,
    *,
    title: str | None = None,
    desc: str | None = None,
    tags: str | None = None,
    tid: int | None = None,
    delay: int | None = None,
) -> dict:
    """投稿:上传视频 → 提交稿件 → BV 写回 upload.json。返回 {bvid, aid}。"""
    rec = upload_json(work)
    if rec.is_file():
        try:
            old = json.loads(rec.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            old = {}
        raise SystemExit(
            f"该条目已投稿过:{old.get('bvid', '?')}(如需重投请删除 {rec})"
        )

    cp = sync_cookie_file()
    if cp is None:
        raise SystemExit(
            "未登录:先在 .env 填 BILI_COOKIE(浏览器复制/yt-dlp 导出后只留 bilibili 域),"
            "或运行 `jpsub upload --login`(主页「登录B站」同效)"
        )

    meta = build_meta(work)
    prefix = load_prefix()
    title = (title or meta["title"]).strip() or meta["title"]
    if prefix:  # 网页保存的标题前缀
        title = prefix + title
    title = title[:80]
    desc = meta["desc"] if desc is None else desc
    tag_list = [t.strip() for t in (tags or meta["tags"]).split(",") if t.strip()]
    tid = int(tid or meta["tid"])
    delay = int(delay if delay is not None else meta["delay"]) or 0

    video_path = _find_upload_video(work)
    print(f"投稿视频:{video_path}")

    data = Data()
    data.copyright = 2  # 转载
    data.source = meta.get("source") or "https://www.bilibili.com"
    data.tid = tid
    data.title = title[:80]
    data.desc = desc
    data.set_tag(tag_list)
    cover = work / "cover.jpg"
    with BiliBili(data) as bili:
        try:
            bili.login(str(cp), str(cp))
        except Exception as e:  # noqa: BLE001  cookie 过期等:提示重新登录
            raise SystemExit(
                f"登录失败(cookie 可能已过期):{e}\n"
                "更新 .env 的 BILI_COOKIE(或 `jpsub upload --login`)后重试"
            ) from None
        part = bili.upload_file(str(video_path), "AUTO", 3)
        part["title"] = title[:80]
        data.append(part)
        if delay:
            data.delay_time(int(time.time()) + delay)
        if cover.is_file():
            try:
                data.cover = bili.cover_up(str(cover)).replace("http:", "")
            except Exception as e:  # noqa: BLE001  封面失败不影响投稿
                print(f"封面上传失败(忽略):{e}")
        ret = bili.submit("web")
    if ret.get("code") != 0:
        raise SystemExit(f"投稿提交失败:{ret}")
    d = ret.get("data") or {}
    if not d.get("bvid"):
        # 没有 bvid 就无法定位稿件;写进 upload.json 会让该条目之后一律被
        # 「已投稿」拦截,等于永久卡住。按失败处理,不落盘。
        raise SystemExit(f"投稿返回缺少 bvid,按失败处理:{ret}")
    out = {"bvid": d["bvid"], "aid": d.get("aid", ""),
           "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    rec.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"投稿成功:{out['bvid']} https://www.bilibili.com/video/{out['bvid']}")
    return out
