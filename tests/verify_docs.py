"""文档站自动检查：links / cross-links / coverage / examples / redirects。

对齐 perfect-docs skill 的 5 项 CI 检查。运行：.venv/bin/python tests/verify_docs.py
规范页在 docs/ 的子目录中：quick-start/、learn/、guides/、reference/、agents/，
导航在仓库根 AGENTS.md 的 Docs Index，另有开发者专题页；旧文档正文在 archive/，只参与 links；
docs/ 根不再保留跳转桩，旧扁平页的去向登记在 docs/urls.redirects.txt。
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def canon_files() -> list[str]:
    out = ["GLOSSARY.md", "docs-checks.md", "web-protocol.md", "bili-maintenance.md"]
    for sub in ["quick-start", "learn", "guides", "reference", "agents"]:
        out += [str(p.relative_to(DOCS)) for p in sorted((DOCS / sub).glob("*.md"))]
    return out


CANON = canon_files() + ["readme.md"]
ARCHIVE = ["../archive/" + p.name for p in sorted((ROOT / "archive").glob("*.md"))]
URL_LIST = DOCS / "urls.txt"
errors: list[str] = []


def url_entries() -> list[str]:
    """重新生成完整 URL 清单：每页 + 每个稳定锚点。"""
    out: list[str] = []
    for name in sorted(CANON):
        _, anchors = load(name)
        out.append(name)
        for a in sorted(anchors):
            if re.match(r"^[a-zA-Z][\w-]*$", a) or re.match(r"^--[a-z]", a):
                out.append(f"{name}#{a}")
    return out


def slug(text: str) -> str:
    text = re.sub(r"[`*_\[\]()]", "", text).strip().lower()
    text = re.sub(r"[^\w\u4e00-\u9fff\s-]", "", text)
    return text.replace(" ", "-")


def anchors_of(text: str) -> set[str]:
    out = set(re.findall(r'<a\s+id="([^"]+)"', text))
    for line in text.splitlines():
        m = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if m:
            out.add(slug(m.group(1)))
    return out


CACHE: dict[str, tuple[str, set[str]]] = {}


def load(name: str) -> tuple[str, set[str]]:
    if name not in CACHE:
        CACHE[name] = ((DOCS / name).read_text(encoding="utf-8"), set())
        CACHE[name] = (CACHE[name][0], anchors_of(CACHE[name][0]))
    return CACHE[name]


# ---------- 1. Links ----------
def check_links() -> None:
    for name in CANON + ARCHIVE:
        text, own_anchors = load(name)
        base = (DOCS / name).parent
        for target in re.findall(r"\]\(([^)]+)\)", text):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if target.endswith((".png", ".jpg", ".txt")):
                continue
            if target.startswith("#"):
                if target[1:] not in own_anchors:
                    errors.append(f"[links] {name}: 锚点不存在 {target}")
                continue
            f, _, frag = target.partition("#")
            if not f.endswith(".md"):
                continue
            p = (base / f).resolve()
            if not p.exists():
                errors.append(f"[links] {name}: 文件不存在 {f}")
                continue
            if frag:
                rel = str(p.relative_to(DOCS))
                if frag not in load(rel)[1]:
                    errors.append(f"[links] {name}: 锚点不存在 {target}")


# ---------- 2. Cross-links ----------
def entry_names() -> set[str]:
    names = set()
    for name in CANON:
        if not name.startswith("reference/"):
            continue
        text, anchors = load(name)
        names |= anchors
        for line in text.splitlines():
            m = re.match(r"^#{2,3}\s+`([^`]+)`", line)
            if m:
                names.add(m.group(1))
    return names


def check_crosslinks() -> None:
    entries = entry_names()
    watch = [n for n in CANON if n.startswith(("learn/", "guides/", "quick-start/"))]
    for name in watch:
        text, _ = load(name)
        stripped = re.sub(r"\[`[^`]+`\]\([^)]+\)", "", text)
        for line_no, line in enumerate(stripped.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for span in re.findall(r"`([^`]+)`", line):
                if " " in span.strip():
                    continue
                token = span.strip().split()[0]
                looks_export = (
                    token.startswith("--")
                    or re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", token) is not None
                    or token
                    in {
                        "screens.json",
                        "cache.json",
                        "masks.json",
                        ".env",
                        "WorkDir",
                        "jpsub",
                    }
                )
                if looks_export and token in entries:
                    errors.append(
                        f"[cross] {name}:{line_no}: export `{token}` 未链接到 entry"
                    )

    # Reference 的每个 entry 须链回 Learn（skill: Reference to Learn）
    for name in CANON:
        if not name.startswith("reference/"):
            continue
        text, _ = load(name)
        if not re.search(r"\]\([^)]*learn/", text):
            errors.append(f"[cross] {name}: 无链回 Learn 的链接")


# ---------- 3. Coverage ----------
def check_coverage() -> None:
    entries = entry_names()
    cli = (ROOT / "jpsub/cli.py").read_text(encoding="utf-8")
    subs = set(re.findall(r'add_parser\(\s*["\'](\w+)["\']', cli))
    flags = set(re.findall(r'"(--[a-z][a-z0-9-]*)"', cli))
    env_keys = set()
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Z][A-Z0-9_]*)\s*=", line)
        if m:
            env_keys.add(m.group(1))
    ref_text = "\n".join(load(n)[0] for n in CANON if n.startswith("reference/"))
    for s in subs:
        if s not in entries:
            errors.append(f"[coverage] 子命令 `{s}` 无 entry")
    for k in sorted(env_keys):
        if k not in entries and not re.search(r"`" + re.escape(k) + r"`", ref_text):
            errors.append(f"[coverage] 配置键 `{k}` 无 entry")
    listed = set(re.findall(r"`(--[a-z][a-z0-9-]*)", ref_text))
    for f in sorted(flags):
        if f not in entries and f not in listed:
            errors.append(f"[coverage] 参数 `{f}` 无 entry")


# ---------- 4. Examples ----------
def check_examples() -> None:
    fence = re.compile(r"^```([^\s`]*)")
    cli = (ROOT / "jpsub/cli.py").read_text(encoding="utf-8")
    subs = set(re.findall(r'add_parser\(\s*["\'](\w+)["\']', cli))
    flags = set(re.findall(r'"(--[a-z][a-z0-9-]*)"', cli))
    for name in CANON:
        text, _ = load(name)
        inside = False
        lang = ""
        for line in text.splitlines():
            m = fence.match(line)
            if not inside and m:
                inside = True
                lang = m.group(1)
                if lang and lang not in {
                    "bash",
                    "sh",
                    "python",
                    "json",
                    "text",
                    "ini",
                    "console",
                }:
                    errors.append(f"[examples] {name}: 未标明用途的代码块 ```{lang}")
                continue
            if inside and line.strip() == "```":
                inside = False
                continue
            if not inside or lang not in {"bash", "sh"}:
                continue
            # shell 块：校验 jpsub 子命令与 --参数对得上源码（rename 即失败）
            for tok in re.findall(r"\b(--[a-z][a-z0-9-]*)", line):
                if tok not in flags:
                    errors.append(f"[examples] {name}: bash 块参数 `{tok}` 源码不存在")
            cm = re.search(r"\bjpsub\s+(\w+)", line)
            if (
                cm
                and cm.group(1) not in subs
                and not re.fullmatch(r"[a-z]{2}\d+", cm.group(1))
            ):
                errors.append(
                    f"[examples] {name}: bash 块子命令 `{cm.group(1)}` 源码不存在"
                )


# ---------- 5. Redirects ----------
def check_redirects() -> None:
    actual = url_entries()
    if not URL_LIST.exists():
        errors.append(f"[redirects] 缺 URL 清单 {URL_LIST.name}")
        return
    if URL_LIST.exists():
        committed = [
            l.strip()
            for l in URL_LIST.read_text(encoding="utf-8").splitlines()
            if l.strip()
        ]
        gone = set(committed) - set(actual)
        # 反向差集:新增页面漏写进 URL 清单同样是漏登记
        for added in sorted(set(actual) - set(committed)):
            errors.append(f"[redirects] 页面 {added} 未登记进 {URL_LIST.name}")
        redir = DOCS / "urls.redirects.txt"
        mapping = {}
        if redir.exists():
            for l in redir.read_text(encoding="utf-8").splitlines():
                if "->" in l:
                    a, b = l.split("->", 1)
                    mapping[a.strip()] = b.strip()
        for g in gone:
            if g not in mapping:
                errors.append(f"[redirects] {g} 离开 URL 清单但无重定向")


def main() -> int:
    """跑五项检查;模块级不再有副作用(import 本模块不该顺手 sys.exit)。"""
    for fn in (
        check_links,
        check_crosslinks,
        check_coverage,
        check_examples,
        check_redirects,
    ):
        fn()
    if errors:
        print(f"文档检查失败：{len(errors)} 项")
        for e in errors[:120]:
            print("  " + e)
        return 1
    print("文档检查通过：links / cross-links / coverage / examples / redirects 全部 OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
