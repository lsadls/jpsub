"""B 站投稿:工作目录成品(默认打码视频>原视频,可用 `video` 指定)+ AI 翻译标题 → 提交 B 站(jpsub/bili.py,自 biliup 裁剪的 vendored 实现)。

登录:复用浏览器里已登录的 cookie(实现见 jpsub/bili_login.py,不扫码、不依赖 biliup-rs)。
真源是 `.env` 的 `BILI_COOKIE`(一个量),`jpsub upload --login` 与主页「登录B站」都写它;
投稿前 `cookie_doc()` 把它在内存里组装成 bili.py 要的文档,不落任何文件。

产物:BV 号写回工作目录 upload.json({bvid, aid, time});重复投稿默认拦截,
`force=True`(页面弹窗确认后/CLI `--force`)先备份旧记录再重投。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import settings, utils, workdir
from .bili import BiliBili, Data


def upload_json(work: Path) -> Path:
    """工作目录 upload.json 路径(投稿记录)。"""
    return work / "upload.json"


def cookie_text() -> str:
    """当前登录 cookie 文本(.env 的 BILI_COOKIE),未配置返回空串。"""
    return str(getattr(settings, "BILI_COOKIE", "") or "").strip()


def cookie_doc() -> dict | None:
    """把 .env 的 BILI_COOKIE 组装成 bili.py 要的 cookie 文档;没配返回 None。

    不落盘:真源就是 `.env` 那一行,`bili.BiliBili.login` 直接吃这个 dict。
    """
    from . import bili_login

    cookies = bili_login.parse_cookie_string(cookie_text())
    if not cookies:
        return None
    return bili_login.cookie_doc(cookies)


def save_login(text: str) -> str:
    """校验 cookie 并保存:只写 .env 的 BILI_COOKIE(唯一真源)。返回用户名。"""
    from . import bili_login

    _, uname = bili_login.check(text)
    settings.set_bili_cookie(text)
    print(
        f"登录成功{(':' + uname) if uname else ''} -> {settings.env_path()}", flush=True
    )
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


def split_tags(text) -> list[str]:
    """标签串切分:逗号(半角/全角)、顿号、空白都算分隔。"""
    return [t for t in re.split(r"[,，、\s]+", str(text or "")) if t]


def tag_groups() -> dict[str, list[str]]:
    """投稿标签组:组名 → 标签列表(`settings.UPLOAD_TAG_GROUPS` 的值可为分隔串或列表)。"""
    out: dict[str, list[str]] = {}
    for name, val in (getattr(settings, "UPLOAD_TAG_GROUPS", None) or {}).items():
        raw = (
            [str(t).strip() for t in val]
            if isinstance(val, (list, tuple, set))
            else split_tags(val)
        )
        tags = [t for t in raw if t]
        if str(name).strip() and tags:
            out[str(name).strip()] = tags
    return out


def pick_tags(info_tags: str, group: str | None = None) -> list[str]:
    """投稿标签默认值:标签组(显式 group > `UPLOAD_TAG_GROUP`) > `UPLOAD_TAGS` >
    info.txt 标签行(仅 `UPLOAD_USE_INFO_TAGS` 为真时)。手写标签在 upload() 里压过这里。"""
    groups = tag_groups()
    name = (
        group
        if group is not None
        else str(getattr(settings, "UPLOAD_TAG_GROUP", "") or "")
    ).strip()
    if name:
        if name not in groups:
            raise SystemExit(
                f"标签组不存在:{name}"
                f"(.env 的 UPLOAD_TAG_GROUPS 里有:{', '.join(groups) or '无'})"
            )
        return list(groups[name])
    if getattr(settings, "UPLOAD_USE_INFO_TAGS", False):
        tags = split_tags(info_tags)
        if tags:
            return tags
    return split_tags(getattr(settings, "UPLOAD_TAGS", ""))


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
        hints={
            "UPLOAD_PREFIX": '  # 投稿标题前缀(如 "[搬运] "),主页「保存前缀」写入这里'
        },
    )
    settings.UPLOAD_PREFIX = one_line
    return p


def compose_title(title: str | None, orig_title: str, prefix: str) -> str:
    """最终稿件标题:标题缺省用 info 原标题,前缀直接拼(不 trim),截 80 字。"""
    t = (title or orig_title).strip() or orig_title
    return (prefix + t)[:80]


# 定时发布可选范围照创作中心投稿页原文:最早 ≥5 分钟 / 最晚 ≤15 天。
# 旧提交接口 `/x/vu/web/add` 卡的是「发布时间离当前时间必须≥2小时且≤15天」(接口 message
# 原文,2026-12-13 实测);页面写着 5 分钟,因为页面走 v3 —— 本仓库提交也已改 v3
# (`jpsub/bili.py` 的 submit_web)。这里只按范围给提示、不拦,真正的判定权交给接口。
DELAY_MIN = 5 * 60
DELAY_MAX = 15 * 86400


def apply_delay(data: Data, delay: int) -> int:
    """把「从现在起延迟 delay 秒」写进稿件(`data.dtime`),返回 10 位时间戳;0 = 立即发布。

    直接赋值,不走 `bili.Data.delay_time`:后者只在 `dtime - now > 7200` 时生效、否则
    **静默丢弃**,于是 `--delay 3600` 会立即发布且毫无提示(2026-12-12 那次投稿即此)。
    这里不设门槛(只对越界打提示),提交前由 `report_delay` 打出距提交的实测秒数,
    传上去之后由 `remote_dtime` 回读确认是否真的排上。
    """
    delay = int(delay or 0)
    if delay <= 0:
        return 0
    data.dtime = int(time.time()) + delay
    if not DELAY_MIN <= delay <= DELAY_MAX:
        print(
            f"提示:定时可选范围是 5 分钟 ~ 15 天,{delay} 秒超出范围:"
            "可能被按立即发布处理,也可能被接口拒绝(那时投稿按失败处理,"
            "要立即发布请填 0)"
        )
    print(f"定时发布:{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(data.dtime))}")
    return int(data.dtime)


def report_delay(dtime: int) -> None:
    """提交前把「定时距提交还剩多少秒」打出来,给拒稿后的排查留一条实测线索。

    `apply_delay` 的基准是开传时刻,而投出去的是提交那一刻:上传、线路探测、封面上传
    一起能吃掉几秒到几十秒。B 站 提交接口对定时的真实下限没有公开文档,这里只报数,
    不改用户选的时间(余量多寡由人看输出判断,不在此臆断门槛)。
    """
    if not dtime:
        return
    left = dtime - int(time.time())
    print(
        f"定时距提交剩 {left} 秒(定于 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(dtime))})"
    )


def remote_dtime(aid: int | str) -> int | None:
    """回读稿件在 B 站的定时时间(立即发布为 0);查不到返回 None。

    只用于投稿后的自检:B 站 对过短的定时可能不报错而直接按立即发布处理,
    回读 `dtime` 是确认「定时真的生效」的唯一证据(接口响应里没有这个字段)。
    """
    import requests

    proxy = settings.PROXY or ""
    try:
        r = requests.get(
            "https://member.bilibili.com/x/web/archives",
            params={"pn": 1, "ps": 50, "status": "is_pubing,pubed,not_pubed,is_review"},
            headers={
                "Cookie": cookie_text(),
                "Referer": "https://member.bilibili.com/",
                "User-Agent": "Mozilla/5.0",
            },
            proxies={"http": proxy, "https": proxy} if proxy else None,
            timeout=15,
        )
        d = r.json()
    except Exception:  # noqa: BLE001  自检失败不影响投稿结果
        return None
    if d.get("code") != 0:
        return None
    for a in (d.get("data") or {}).get("arc_audits") or []:
        ar = a.get("Archive") or {}
        # aid 与 bvid 都认:投稿返回里 aid 偶尔缺失,拿 bvid 兜住
        if str(ar.get("aid")) == str(aid) or str(ar.get("bvid")) == str(aid):
            return int(ar.get("dtime") or 0)
    return None


def check_delay(aid: int | str, delay: int) -> None:
    """投稿后自检定时是否生效:没排上就明确告警,不再静默按立即发布处理。

    `delay` 是本次请求的秒数,只用来把「超出 B 站 可选范围」和「范围内仍被忽略」
    两种原因分开说,免得告警文案把责任推给一个并不存在的越界。
    """
    print("回读定时状态…")
    got = remote_dtime(aid)
    if got is None:
        print("提示:没能回读稿件的定时时间,请到创作中心确认「定时发布」是否排上")
        return
    if got:
        return
    why = (
        f"本次 {delay} 秒在定时可选范围(5 分钟 ~ 15 天)之外"
        if not DELAY_MIN <= int(delay) <= DELAY_MAX
        else "本次秒数在 B 站 可选范围内,但接口没接受"
    )
    print(
        f"警告:B 站 没接受定时,该稿件按立即发布处理({why})。"
        "请到创作中心「稿件编辑」改成定时,或调整 --delay 后重投"
    )


def build_meta(work: Path) -> dict:
    """组装稿件元信息(主页确认表单预填用):{title, desc, tags, tid, delay}。

    标题默认 info.txt 原标题(不翻译,由用户在弹窗里填);简介 = 原标题/原作者/
    投稿时间/原视频 URL + 多行原简介(网盘行下载时已剔除),不含标签行;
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
    groups = tag_groups()
    return {
        "title": info["title"] or "",
        "orig_title": info["title"],
        "desc": desc,
        "tags": ", ".join(pick_tags(info["tags"])),
        "tag_groups": [{"name": k, "tags": ", ".join(v)} for k, v in groups.items()],
        "tag_group": str(getattr(settings, "UPLOAD_TAG_GROUP", "") or ""),
        "tid": settings.UPLOAD_TID,
        "delay": settings.UPLOAD_DELAY,
        "source": info["url"],
    }


# 派生产物后缀 → 中文短名(后缀本身以 `workdir.PRODUCT_SUFFIXES` 为唯一真源)
_PRODUCT_NAMES = {".masked": "打码", ".burned": "烧录", ".cut": "切片"}


def _product_parts(path: Path) -> list[str]:
    """拆出文件名尾部叠着的派生产物后缀:如 `a.masked.burned.mp4` → `[".masked", ".burned"]`。

    判据与 `workdir.is_product` 同源(`PRODUCT_SUFFIXES` + `stem.endswith`),只是逐个剥掉、
    保留顺序 —— 不自己另立一套「含 .masked 子串」的规则。
    """
    stem = path.stem.lower()
    parts: list[str] = []
    while True:
        for suf in workdir.PRODUCT_SUFFIXES:
            if stem.endswith(suf):
                parts.insert(0, suf)
                stem = stem[: -len(suf)]
                break
        else:
            return parts


def _video_label(path: Path) -> str:
    """投稿候选的中文标签:`打码版`/`烧录版`/`打码+烧录版`… 无产物后缀则为 `原视频`。"""
    parts = _product_parts(path)
    if not parts:
        return "原视频"
    return "+".join(_PRODUCT_NAMES.get(x, x.lstrip(".")) for x in parts) + "版"


def _pick_rank(path: Path) -> int:
    """默认投稿优先序:0 = 纯打码版(旧行为里唯一会被自动选中的产物),1 = 原视频,2 = 其它产物。

    烧录/切片/打码+烧录版一律排最后:它们是否带字幕、带打码由用户自己判断,只在
    `--video`/下拉显式选中时才投(见 docs/learn/18-投稿.md)。
    """
    parts = _product_parts(path)
    if parts == [".masked"]:
        return 0
    return 1 if not parts else 2


def list_videos(work: Path) -> list[dict]:
    """工作目录内可投稿的视频:[{name, label, size}],按默认优先序排列。

    只列目录本层的视频文件(含 `.masked`/`.burned`/`.cut` 派生产物),`output/<条目>/` 之外的
    路径一律不进来 —— 网页下拉与 `--video` 都以这份名单为准。排序只用于展示;
    真正「不指定时投哪个」由 `_find_upload_video` 决定。
    """
    work = Path(work)
    if not work.is_dir():
        return []
    found = [
        p for p in work.iterdir() if p.is_file() and p.suffix.lower() in utils.VID_EXTS
    ]
    rows = [
        {"name": p.name, "label": _video_label(p), "size": p.stat().st_size}
        for p in found
    ]
    rows.sort(
        key=lambda r: (
            _pick_rank(work / r["name"]),
            utils.VID_EXTS.index(Path(r["name"]).suffix.lower()),
            r["name"],
        )
    )
    return rows


def default_video(work: Path) -> Path:
    """不指定 `--video` 时投哪个:纯打码版 > 原视频(沿用 `WorkDir.video()` 的同名优先)。

    只认这两类,与改动前的行为逐项等价:没有打码版就投原视频,绝不自动投烧录/切片版;
    都没有(只剩派生产物)时报错并提示用 `--video` 指定。
    """
    work = Path(work)
    rows = list_videos(work)  # 已按 (rank, 扩展名, 名字) 排好,rank 0 即纯打码版
    if not rows:
        raise SystemExit(f"错误:{work} 里没有视频文件")
    masked = [r["name"] for r in rows if _pick_rank(work / r["name"]) == 0]
    if masked:
        return work / masked[0]
    v = workdir.WorkDir.at(work).video()
    if v is not None:
        return v
    raise SystemExit(
        f"错误:{work} 里只有派生产物,请用 --video 指定要投哪个"
        f"(可选:{'、'.join(r['name'] for r in rows)})"
    )


def _find_upload_video(work: Path, name: str | None = None) -> Path:
    """定位投稿视频:指定 `name` 时用它,否则走 `default_video`。

    `name` 必须是 `list_videos` 的候选之一(即工作目录本层的视频文件),
    不接受路径,避免把任意文件投出去。
    """
    if not name:
        return default_video(work)
    rows = list_videos(work)
    if not rows:
        raise SystemExit(f"错误:{work} 里没有视频文件")
    for r in rows:
        if r["name"] == name:
            return Path(work) / r["name"]
    raise SystemExit(
        f"错误:{work} 里没有视频 {name}(可选:{'、'.join(r['name'] for r in rows)})"
    )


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
    tag_group: str | None = None,
    tid: int | None = None,
    delay: int | None = None,
    video: str | None = None,
    prefix: str | None = None,
    force: bool = False,
) -> dict:
    """投稿:上传视频 → 提交稿件 → BV 写回 upload.json。返回 {bvid, aid}。

    已有 upload.json(该条目投稿过)时默认拦截;``force=True`` 先备份旧记录再重投。
    """
    rec = upload_json(work)
    if rec.is_file():
        try:
            old = json.loads(rec.read_text(encoding="utf-8"))
        except json.JSONDecodeError, OSError:
            old = {}
        if not force:
            raise SystemExit(
                f"该条目已投稿过:{old.get('bvid', '?')}"
                f"(如需重投请加 --force,或删除 {rec})"
            )
        try:
            workdir.WorkDir.at(work).backup(rec, name="upload")
        except OSError as e:  # 覆盖前先备份:备份不成就不重投
            raise SystemExit(f"备份旧投稿记录失败,已中止:{e}") from None
        print(
            f"重新投稿:旧记录 {old.get('bvid', '?')} "
            f"已备份到 {workdir.HIDDEN_DIR}/backup/"
        )

    doc = cookie_doc()
    if doc is None:
        raise SystemExit(
            "未登录:先在 .env 填 BILI_COOKIE(浏览器复制/yt-dlp 导出后只留 bilibili 域),"
            "或运行 `jpsub upload --login`(主页「登录B站」同效)"
        )

    meta = build_meta(work)
    # prefix=None 用 .env 保存的前缀(CLI 默认);给定值(含空串)只用于本次,不落盘
    prefix = load_prefix() if prefix is None else prefix
    title = compose_title(title, meta["title"], prefix)
    desc = meta["desc"] if desc is None else desc
    # 手写标签(--tags/弹窗输入)压过一切;否则按 --tag-group > UPLOAD_TAG_GROUP > 兜底
    tag_list = (
        split_tags(tags) if tags else pick_tags(read_info(work)["tags"], tag_group)
    )
    tid = int(tid or meta["tid"])
    delay = int(delay if delay is not None else meta["delay"]) or 0

    video_path = _find_upload_video(work, video)
    print(f"投稿视频:{video_path}")

    data = Data()
    data.copyright = 2  # 转载
    data.source = meta.get("source") or "https://www.bilibili.com"
    data.tid = tid
    data.title = title[:80]
    data.desc = desc
    data.set_tag(tag_list)
    dtime = apply_delay(data, delay)  # 定时发布;0 = 立即
    cover = work / "cover.jpg"
    with BiliBili(data) as bili:
        try:
            bili.login(None, doc)
        except Exception as e:  # noqa: BLE001  cookie 过期等:提示重新登录
            raise SystemExit(
                f"登录失败(cookie 可能已过期):{e}\n"
                "更新 .env 的 BILI_COOKIE(或 `jpsub upload --login`)后重试"
            ) from None
        part = bili.upload_file(str(video_path), "AUTO", 3)
        part["title"] = title[:80]
        data.append(part)
        if cover.is_file():
            try:
                data.cover = bili.cover_up(str(cover)).replace("http:", "")
            except Exception as e:  # noqa: BLE001  封面失败不影响投稿
                print(f"封面上传失败(忽略):{e}")
        report_delay(dtime)  # 上传耗时吃掉多少余量,提交前报实测秒数
        ret = bili.submit("web")
    if ret.get("code") != 0:
        raise SystemExit(f"投稿提交失败:{ret}")
    d = ret.get("data") or {}
    if not d.get("bvid"):
        # 没有 bvid 就无法定位稿件;写进 upload.json 会让该条目之后一律被
        # 「已投稿」拦截,等于永久卡住。按失败处理,不落盘。
        raise SystemExit(f"投稿返回缺少 bvid,按失败处理:{ret}")
    out = {
        "bvid": d["bvid"],
        "aid": d.get("aid", ""),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    rec.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"投稿成功:{out['bvid']} https://www.bilibili.com/video/{out['bvid']}")
    if dtime:
        check_delay(out["aid"] or out["bvid"], delay)
    return out
