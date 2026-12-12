"""前端静态资源:三个本地页面的 HTML/CSS/JS 都是磁盘上的真实文件。

以前的页面正文写在 ``home.py`` / ``edit.py`` / ``mask.py`` 的字符串常量里,改一行
样式也要动 Python。现在统一放在 ``jpsub/web/``:

- ``webassets.page()`` 读页面模板,读到后用 :func:`jpsub.webapp.render_page` 做单遍
  占位符替换;
- ``webassets.read_text()`` 供 ``GET /web/<file>`` 静态路由使用,拒绝 ``..``、绝对
  路径与未知扩展名;
- 资源随包安装(``pyproject.toml`` 的 ``package-data``),缺失时明确报错而不是回退
  到内联副本——回退会让「改了文件却没生效」变成静默问题。
"""

from __future__ import annotations

from importlib import resources
from pathlib import PurePosixPath

WEB_DIR = "web"

#: 允许对外提供的静态资源扩展名(白名单,其余一律 404)。
#: 不含 ``.html``:页面模板由服务端渲染后返回,模板本身不直接对外。
_CTYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


#: 可读取的资源类型:服务端读模板(``.html``)也算,但只有 _CTYPES 里的能对外提供
_READABLE = {*_CTYPES, ".html"}


def serveable(name: str) -> bool:
    """该资源能否由 ``GET /web/<file>`` 直接返回(模板 .html 不对外)。"""
    return PurePosixPath(str(name)).suffix.lower() in _CTYPES


def _resolve(name: str) -> PurePosixPath:
    """校验并规范化资源名:只允许 ``jpsub/web/`` 下的相对路径。"""
    p = PurePosixPath(str(name).replace("\\", "/"))
    if not p.name or p.is_absolute() or ".." in p.parts:
        raise ValueError(f"非法的前端资源名:{name!r}")
    if p.suffix.lower() not in _READABLE:
        raise ValueError(f"不支持的前端资源类型:{name!r}")
    return p


def read_bytes(name: str) -> bytes:
    p = _resolve(name)
    try:
        return resources.files(__package__).joinpath(WEB_DIR, p.as_posix()).read_bytes()
    except (FileNotFoundError, ModuleNotFoundError) as e:
        raise FileNotFoundError(
            f"缺少前端资源 jpsub/{WEB_DIR}/{p.as_posix()}"
            f"(打包时需包含 package-data jpsub/{WEB_DIR}/*)"
        ) from e


def read_text(name: str) -> str:
    return read_bytes(name).decode("utf-8")


def ctype(name: str) -> str:
    return _CTYPES.get(
        PurePosixPath(str(name)).suffix.lower(), "application/octet-stream"
    )


def exists(name: str) -> bool:
    try:
        return (
            resources.files(__package__)
            .joinpath(WEB_DIR, _resolve(name).as_posix())
            .is_file()
        )
    except ValueError, ModuleNotFoundError:
        return False


def page(name: str) -> str:
    """页面模板正文(占位符未替换)。"""
    return read_text(name)
