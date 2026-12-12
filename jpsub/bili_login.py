"""B 站登录:复用浏览器里已有的登录 cookie,不扫码、不依赖已归档的 biliup-rs。

做法是把浏览器中已登录 B 站的 cookie(`SESSDATA=...; bili_jct=...; DedeUserID=...`)
粘进来,校验后写进 `.env` 的 `BILI_COOKIE`(唯一真源);投稿时 `cookie_doc()` 在内存里
组装成 biliup 兼容的文档(`cookie_info.cookies` + `token_info`)直接交给
`jpsub/bili.py` 的 `login_by_cookies`,不落任何文件。
"""

from __future__ import annotations

import json
import re

import requests

NAV = "https://api.bilibili.com/x/web-interface/nav"
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# 缺了这些就没法投稿:前者是登录态,后者是投稿接口要的 csrf
REQUIRED = ("SESSDATA", "bili_jct")


class LoginError(RuntimeError):
    """登录流程失败(解析/校验/网络),消息可直接展示给用户。"""


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
    return s


def parse_cookie_string(text: str) -> list[dict]:
    """解析粘贴来的 cookie:支持 `k=v; k=v`、换行分隔、cookies.json/{k: v} JSON,
    以及 yt-dlp 导出的 Netscape cookies.txt。"""
    text = (text or "").strip()
    if not text:
        return []
    if text[0] in "[{":
        try:
            doc = json.loads(text)
        except ValueError:
            doc = None
        if isinstance(doc, dict) and isinstance(doc.get("cookie_info"), dict):
            items = doc["cookie_info"].get("cookies") or []
            return [
                {"name": str(c["name"]), "value": str(c.get("value", ""))}
                for c in items
                if isinstance(c, dict) and c.get("name")
            ]
        if isinstance(doc, list):
            return [
                {"name": str(c["name"]), "value": str(c.get("value", ""))}
                for c in doc
                if isinstance(c, dict) and c.get("name")
            ]
        if isinstance(doc, dict):
            return [{"name": str(k), "value": str(v)} for k, v in doc.items()]
    # yt-dlp / 浏览器扩展导出的 Netscape cookies.txt:7 列 Tab 分隔,第 6/7 列是 name/value
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if any(len(ln.split("\t")) >= 7 and not ln.startswith("# ") for ln in lines):
        out: list[dict] = []
        for ln in lines:
            if ln.startswith("#") and not ln.startswith("#HttpOnly_"):
                continue
            cols = ln.split("\t")
            if len(cols) < 7:
                continue
            name, value = cols[5].strip(), cols[6].strip()
            if name:
                out.append({"name": name, "value": value})
        return out
    out = []
    for part in re.split(r"[;\n\r]+", text):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if name:
            out.append({"name": name, "value": value})
    return out


def cookie_doc(cookies: list[dict]) -> dict:
    """组装 biliup 兼容的 cookie 文档(`cookie_info.cookies` + `token_info`)。

    与旧 biliup-rs 生成的 cookies.json 同构,只是不落盘:`bili.BiliBili.login`
    直接吃这个 dict。复用 cookie 拿不到 access/refresh token,`bili.py` 只记录它们。
    """
    return {
        "cookie_info": {"cookies": cookies, "domains": [".bilibili.com"]},
        "token_info": {"access_token": "", "refresh_token": ""},
        "platform": "BiliTV",
    }


def verify(cookies: list[dict], s: requests.Session | None = None) -> str:
    """用拿到的 cookies 调 nav 接口,确认登录态可用;返回用户名。"""
    sess = s or _session()
    sess.cookies.update({c["name"]: c["value"] for c in cookies})
    try:
        r = sess.get(NAV, timeout=15)
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise LoginError(f"校验登录态失败:{e}") from e
    if data.get("code") != 0:
        raise LoginError(
            f"cookie 无效或已过期:{data.get('message') or data.get('code')}"
        )
    return str((data.get("data") or {}).get("uname") or "")


def check(text: str) -> tuple[list[dict], str]:
    """解析 + 必填校验 + 调 nav 校验;返回 (cookies, 用户名)。失败抛 LoginError。"""
    cookies = parse_cookie_string(text)
    names = {c["name"] for c in cookies}
    missing = [n for n in REQUIRED if n not in names]
    if missing:
        raise LoginError(
            f"cookie 里缺少 {', '.join(missing)}:请在浏览器登录 B 站后复制完整 cookie"
            "(开发者工具 → 网络 → 任意 bilibili 请求的 Cookie 请求头)"
        )
    return cookies, verify(cookies)
