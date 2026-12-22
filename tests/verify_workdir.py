"""工作目录 module 验收:WorkDir 接口、布局等价、迁移彻底性、真实目录冒烟。

用法:`.venv/bin/python tests/verify_workdir.py`

比对基准 `tests/fixtures/workdir_golden/layout.json` 是改动前用旧实现
(utils/handoff/pipeline 的 30 个函数)在同一批合成目录上捕获的;这里用
`workdir.WorkDir` 重算并逐项比对。
"""

from __future__ import annotations

import ast
import io
import json
import re
import shutil
import subprocess
import sys
import time
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "workdir_golden" / "layout.json"

passed = 0
failed = 0
failures: list[str] = []


def ok(name: str) -> None:
    global passed
    passed += 1
    print(f"[ok  ] {name}")


def fail(name: str, detail: str = "") -> None:
    global failed
    failed += 1
    failures.append(name)
    print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        ok(name)
    else:
        fail(name, detail)


def _post(addr: str, path: str, payload: dict) -> tuple[int, dict]:
    """进程内 POST JSON,返回 (状态码, 解析后的响应体)。"""
    import urllib.request

    req = urllib.request.Request(
        addr + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def src_code(rel: str) -> str:
    """源码去掉注释与 docstring 后的文本。

    判定唯一性这类断言查的是「代码里还有没有内联拼路径」，注释和文档里提到
    `.jpsub/segments.json` 是正常说明，不该算违规。
    """
    text = (ROOT / rel).read_text(encoding="utf-8")
    spans: list[tuple[int, int, int, int]] = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            spans.append((*tok.start, *tok.end))
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            spans.append(
                (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)
            )
    rows = [list(line) for line in text.splitlines()]
    for srow, scol, erow, ecol in spans:
        for row in range(srow, erow + 1):
            line = rows[row - 1]
            start = scol if row == srow else 0
            end = ecol if row == erow else len(line)
            for col in range(start, min(end, len(line))):
                line[col] = " "
    return "\n".join("".join(r) for r in rows)


# ---- A1:接口与判定唯一性 ----


def check_interface() -> None:
    from jpsub import workdir

    for sym in ("WorkDir", "HIDDEN_DIR", "SCREENS_NAME"):
        check(f"A1 workdir 公开 {sym}", hasattr(workdir, sym))
    for gone in ("ORIG_NAME",):
        check(f"A1 workdir 不再公开 {gone}", not hasattr(workdir, gone))
    w = workdir.WorkDir.at("/tmp/x")
    for attr in (
        "root",
        "name",
        "stem",
        "hidden",
        "screens",
        "cache",
        "comment",
        "masks",
        "ocr_cache",
        "crop_file",
        "style",
        "backups",
        "info",
        "cover",
        "ass",
    ):
        check(f"A1 WorkDir.{attr}", hasattr(w, attr))
    for gone in ("segments", "segments_orig"):
        check(f"A1 WorkDir 不再有 {gone}", not hasattr(w, gone))
    for meth in (
        "of",
        "at",
        "default",
        "named",
        "output_root",
        "archive_root",
        "is_work",
        "exists",
        "ensure",
        "archived",
        "is_archived",
        "archive",
        "unarchive",
        "video",
        "product",
        "tags",
        "read_crop",
        "resolve_crop",
        "read_screens",
        "write_screens",
        "restore_baseline",
        "backup",
        "backup_names",
        "backup_src",
    ):
        check(f"A1 WorkDir.{meth}()", callable(getattr(w, meth, None)))
    for gone in (
        "read_segments",
        "write_segments",
        "save_orig",
        "restore_from_orig",
        "save_screens",
    ):
        check(f"A1 WorkDir 不再有 {gone}()", not callable(getattr(w, gone, None)))
    for gone in ("read_meta", "write_meta"):
        from jpsub import handoff

        check(f"A1 handoff 不再有 {gone}", not hasattr(handoff, gone))

    # 判定只有一处:utils/home 不再内联判断
    utext = src_code("jpsub/utils.py")
    for token in (".jpsub", "segments.json", "info.txt", "cover.jpg"):
        check(f"A1 utils 不再内联判定 {token}", token not in utext)
    htext = src("jpsub/home.py")
    check("A1 home 用 WorkDir.is_work 判定目录", "workdir.WorkDir.is_work(" in htext)
    check(
        "A1 home 不再内联 HIDDEN_DIR 判定",
        "(p / workdir.HIDDEN_DIR).is_dir()" not in htext
        and "(p / handoff.HIDDEN_DIR).is_dir()" not in htext,
    )


def check_isolation() -> None:
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r}); import jpsub.workdir;"
        "bad=[m for m in ('jpsub.cli','jpsub.home','jpsub.mask','jpsub.edit',"
        "'jpsub.webapp','jpsub.pipeline') if m in sys.modules];"
        "print('LEAK', bad) if bad else print('CLEAN')"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    check(
        "A1 导入 workdir 不引入上层模块", r.stdout.strip() == "CLEAN", r.stdout.strip()
    )


# ---- A2:迁移彻底性 ----


REMOVED = {
    "jpsub/utils.py": [
        "output_root",
        "default_work",
        "work_of",
        "work_of_name",
        "find_video",
        "named_video",
        "load_tags",
        "backup",
        "backup_names",
        "backup_src",
    ],
    "jpsub/handoff.py": [
        "hidden_dir",
        "seg_path",
        "orig_path",
        "cache_path",
        "comment_path",
        "masks_path",
        "ocr_cache_path",
        "crop_path",
        "style_path",
        "backup_dir",
        "item_stem",
        "save_orig",
        "restore_from_orig",
    ],
    "jpsub/pipeline.py": ["ass_path", "product_out", "read_work_crop", "resolve_crop"],
    "jpsub/cli.py": [
        "_output_root",
        "_default_work",
        "_work_of",
        "_ass_path",
        "_find_ass",
        "_find_video",
        "_product_out",
        "_read_crop",
        "_backup",
        "_backup_names",
        "_backup_src",
        "_load_tags",
    ],
}


def check_removed() -> None:
    for rel, names in REMOVED.items():
        text = src(rel)
        for name in names:
            check(
                f"A2 {Path(rel).name} 不再定义 {name}",
                f"def {name}(" not in text,
            )
    # 全仓不得再引用被删符号
    # 用 Python 自己扫,不依赖宿主机有没有 grep
    pat = re.compile(
        "|".join(
            f"(?:utils|handoff|pipeline|cli)\\.{n}\\b"
            for names in REMOVED.values()
            for n in names
        )
    )
    hits: list[str] = []
    files = [
        *sorted((ROOT / "jpsub").rglob("*.py")),
        *sorted((ROOT / "tests").rglob("*.py")),
    ]
    for p in files:
        if p.name in ("workdir.py", "verify_workdir.py"):
            continue  # 定义处与断言处本身会提到这些符号
        for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if pat.search(ln):
                hits.append(f"{p.relative_to(ROOT)}:{i}:{ln.strip()[:80]}")
    check("A2 全仓无被删符号的引用", not hits, hits[0] if hits else "")
    check(
        "A2 mask 不再用 parent.parent 反推", "parent.parent" not in src("jpsub/mask.py")
    )


# ---- A3:布局等价(与改动前快照逐项比对) ----


def check_golden() -> None:
    from jpsub import home, settings
    from jpsub.workdir import WorkDir

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    root = Path(harness.scratch(prefix="wdverify-"))
    try:

        def mk(path: Path, files=(), dirs=()) -> Path:
            path.mkdir(parents=True, exist_ok=True)
            for d in dirs:
                (path / d).mkdir(parents=True, exist_ok=True)
            for f in files:
                (path / f).write_text("x", encoding="utf-8")
            return path

        out = mk(root / "output")
        cases = {
            "full": mk(
                out / "条目A_sm12345",
                ["info.txt", "cover.jpg", "条目A_sm12345.mp4", "条目A_sm12345.ass"],
                [".jpsub"],
            ),
            "hidden_only": mk(out / "条目B", ["条目B.mp4"], [".jpsub"]),
            "info_only": mk(out / "条目C", ["info.txt", "条目C.mp4"]),
            "screens_only": mk(out / "条目D", ["screens.json", "v.mp4"]),
            "cover_only": mk(out / "条目E", ["cover.jpg"]),
            "bare_video": mk(out / "条目F", ["条目F.mp4"]),
            "empty_dir": mk(out / "条目G"),
            "nested": mk(out / "条目H" / "sub", ["x.mp4"]),
        }
        OUT = WorkDir.output_root().root

        def rel(p: Path | None) -> str | None:
            if p is None:
                return None
            p = Path(p)
            for base, pre in ((root, ""), (OUT, "output:")):
                try:
                    return pre + str(p.relative_to(base))
                except ValueError:
                    continue
            return str(p)

        # 视频位置 → WorkDir.of
        got_video = {}
        for name, d in cases.items():
            for v in sorted(d.glob("*.mp4")):
                got_video[f"{name}:{rel(v)}"] = rel(WorkDir.of(v).root)
        got_video["loose:output/散.mp4"] = rel(WorkDir.of(out / "散.mp4").root)
        check(
            "A3 视频 → 工作目录判定与改动前一致",
            got_video == golden["video_cases"],
            str(
                {
                    k: (v, golden["video_cases"].get(k))
                    for k, v in got_video.items()
                    if golden["video_cases"].get(k) != v
                }
            ),
        )

        # 布局
        got_layout = {}
        for name in (
            "full",
            "hidden_only",
            "info_only",
            "screens_only",
            "cover_only",
            "bare_video",
            "empty_dir",
        ):
            w = cases[name]
            wd = WorkDir.at(w)
            got_layout[name] = {
                "item_stem": wd.name,
                "hidden_dir": rel(wd.hidden),
                "screens_path": rel(wd.screens),
                "cache_path": rel(wd.cache),
                "comment_path": rel(wd.comment),
                "masks_path": rel(wd.masks),
                "ocr_cache_path": rel(wd.ocr_cache),
                "crop_path": rel(wd.crop_file),
                "style_path": rel(wd.style),
                "backup_dir": rel(wd.backups),
                "ass_path": rel(wd.ass),
                "read_work_crop": wd.read_crop(),
                "resolve_crop_default": wd.resolve_crop(str(settings.CROP)),
                "find_video": rel(wd.video()),
                "load_tags": wd.tags(),
                "is_work_broad": WorkDir.is_work(w),
            }
        diffs = {
            case: {
                k: (v, golden["layout"][case].get(k))
                for k, v in got.items()
                if golden["layout"][case].get(k) != v
            }
            for case, got in got_layout.items()
        }
        diffs = {k: v for k, v in diffs.items() if v}
        check(
            "A3 布局(11 个内部路径/ASS/视频/标签/判定)与改动前一致",
            not diffs,
            str(diffs)[:400],
        )

        # 命名
        misc = {
            "output_root": "output_root",
            "default_work": rel(WorkDir.default(Path("/tmp/x/视频名.mp4")).root),
            "work_of_name": rel((WorkDir.at(out) / "条目A_sm12345").root),
            "product_out": rel(
                WorkDir.of(cases["full"] / "条目A_sm12345.mp4").product(
                    cases["full"] / "条目A_sm12345.mp4", ".masked.mp4"
                )
            ),
            "product_out_bare": rel(
                WorkDir.of(Path("/tmp/zz/other.mp4")).product(
                    Path("/tmp/zz/other.mp4"), ".burn.mp4"
                )
            ),
            "ass_strip": {
                n: WorkDir.at(Path("/tmp") / n).ass.name
                for n in (
                    "普通名",
                    "条目_sm12345",
                    "a_b_c_sm9",
                    "x_SM99",
                    "尾_sm12_sm34",
                    "下划线_",
                )
            },
        }
        diffs2 = {
            k: (v, golden["misc"].get(k))
            for k, v in misc.items()
            if golden["misc"].get(k) != v
        }
        check("A3 产物命名与条目名去尾规则一致", not diffs2, str(diffs2)[:300])

        # 备份
        wd = WorkDir.at(cases["full"])
        srcf = cases["full"] / "info.txt"
        wd.backup(srcf, name="固定名")
        wd.backup(srcf, name="固定名")
        wd.backup(srcf)
        import re as _re

        def norm(name: str) -> str:
            return _re.sub(r"^\d{8}-\d{6}(-\d+)?\.tar\.gz$", "<ts>.tar.gz", name)

        got_backup = {
            "names": sorted(norm(p.name) for p in wd.backups.iterdir()),
            "backup_names": sorted(norm(n) for n in wd.backup_names("info.txt")),
            "backup_src_exists": wd.backup_src(
                min(p.name for p in wd.backups.iterdir()), "info.txt"
            ).is_file(),
        }
        check(
            "A3 备份命名/去重序号/列表/定位与改动前一致",
            got_backup == golden["backup"],
            str(got_backup),
        )

        # 选片语义:扩展名顺序敏感、大小写敏感(改动前 utils.find_video 的口径)
        def pick(files: list[str], dirname: str = "") -> str | None:
            """dirname 为空时用文件名拼目录名(钉扩展名顺序);否则钉目录名匹配规则。"""
            name = dirname or ("_".join(files) if files else "空")
            d = mk(root / "pick" / name)
            for f in files:
                (d / f).write_text("x", encoding="utf-8")
            v = WorkDir.at(d).video()
            return v.name if v else None

        got_pick = {
            "多视频混合扩展名": pick(["a.mkv", "b.mp4"]),
            "大写扩展名": pick(["x.MP4"]),
            "目录名带id+原始同名": pick(["zzz.mkv", "标题.mp4"]),
            "info+混合": pick(["q.mkv", "r.mp4"]),
            "webm优先": pick(["s.webm", "t.mp4"]),
            "仅隐藏文件": pick([]),
        }
        want_pick = {
            "多视频混合扩展名": "b.mp4",
            "大写扩展名": None,
            "目录名带id+原始同名": "标题.mp4",
            "info+混合": "r.mp4",
            "webm优先": "t.mp4",
            "仅隐藏文件": None,
        }
        # 首选分支必须匹配「目录全名」而非「去尾部 id 的名字」:带 _sm<id> 的目录里
        # 若优先去 id 的名字,会先命中 .masked.mp4 / .burned.mp4 这类产物
        got_pick_id = {
            "带id_原始+masked产物": pick(
                ["x_sm111.mp4", "x_sm111.masked.mp4"], "x_sm111"
            ),
            "带id_原始+burned产物": pick(
                ["x_sm222.mp4", "x_sm222.burned.mp4"], "x_sm222"
            ),
            "带id_两个mp4": pick(["y_sm333.mp4", "y.mp4"], "y_sm333"),
            "带id_首选落空按扩展名序": pick(["x.mp4", "a.mp4"], "z_sm444"),
            "带id_去id名+产物": pick(["标题.mp4", "标题.masked.mp4"], "标题_sm111"),
            "只剩产物": pick(["仅产物.masked.mp4", "仅产物.burned.mp4"]),
            "原视频+cut产物": pick(["c.mp4", "c.cut.mp4"]),
        }
        want_pick_id = {
            "带id_原始+masked产物": "x_sm111.mp4",
            "带id_原始+burned产物": "x_sm222.mp4",
            "带id_两个mp4": "y_sm333.mp4",
            "带id_首选落空按扩展名序": "a.mp4",
            "带id_去id名+产物": "标题.mp4",  # 产物(.masked/.burned/.cut)一律跳过,不再当原视频
            "只剩产物": None,
            "原视频+cut产物": "c.mp4",
        }
        got_pick.update({f"id:{k}": v for k, v in got_pick_id.items()})
        want_pick.update({f"id:{k}": v for k, v in want_pick_id.items()})
        check(
            "A3 选片规则(扩展名顺序/大小写/首选目录全名)与改动前一致",
            got_pick == want_pick,
            str(
                {
                    k: (v, want_pick.get(k))
                    for k, v in got_pick.items()
                    if want_pick.get(k) != v
                }
            ),
        )

        # 主页扫描
        got_scan = [
            {k: v for k, v in d.items() if k in ("name", "legacy_video")}
            for d in home._scan_output(out)
        ]
        check(
            "A3 主页条目扫描结果一致", got_scan == golden["scan_output"], str(got_scan)
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---- A3 补充:屏结构与还原基线 ----


def check_baseline() -> None:
    """还原基线靠屏 `text` 重建,不再有 segments.orig.json/comment/long 元信息。"""
    from jpsub import handoff
    from jpsub.segment import Segment
    from jpsub.workdir import WorkDir

    tmp = Path(harness.scratch(prefix="wdrestore-"))
    try:
        wd = WorkDir.at(tmp / "条目")
        wd.ensure()
        # OCR 链路:两屏整段,拆句后每屏两子项并带译文
        screens = handoff.wrap_segments(
            [Segment(0.0, 1.0, "あい"), Segment(1.0, 2.0, "うえ")]
        )
        wd.write_screens(screens)
        check("A3 screens.json 由 wrap_segments 写出", wd.screens.is_file())
        check("A3 OCR 每段一屏不算拆句", not handoff.is_split(wd.read_screens()))
        raw = json.loads(wd.screens.read_text(encoding="utf-8"))
        check(
            "A3 screens.json 只有 screens 键,无 comment/long",
            set(raw) == {"screens"}
            and all(
                set(s) == {"start", "end", "text", "segments"} for s in raw["screens"]
            ),
            str(raw)[:200],
        )
        # 长文拆句:子项时间分摊、tr 非空;write_segments 按重叠归回旧屏并保留 text
        split = [
            Segment(0.0, 0.4, "あ", tr="啊"),
            Segment(0.4, 1.0, "い", tr="咦"),
            Segment(1.0, 1.5, "う", tr="呜"),
            Segment(1.5, 2.0, "え", tr="诶"),
        ]
        handoff.write_segments(split, wd.screens)
        got = wd.read_screens()
        check(
            "A3 拆句后仍是两屏且保留屏 text", [s.text for s in got] == ["あい", "うえ"]
        )
        check(
            "A3 子项按重叠最长归属各屏",
            [[x.text for x in s.segments] for s in got] == [["あ", "い"], ["う", "え"]],
            str([[x.text for x in s.segments] for s in got]),
        )
        check("A3 拆过句 is_split 为真", handoff.is_split(got))
        n = wd.restore_baseline()
        back = handoff.read_segments(wd.screens)
        check("A3 restore_baseline 段数=整屏条数", n == 2, str(n))
        check(
            "A3 restore_baseline 换回整条原文并清译文",
            [(s.start, s.end, s.text, s.tr) for s in back]
            == [(0.0, 1.0, "あい", None), (1.0, 2.0, "うえ", None)],
            str(back),
        )
        check(
            "A3 还原后屏 text 仍在",
            [s.text for s in wd.read_screens()] == ["あい", "うえ"],
        )

        # 视觉整读屏(无 text):只清译文,保留子项原文
        wd2 = WorkDir.at(tmp / "视觉")
        wd2.write_screens(
            [
                handoff.Screen(
                    0.0,
                    3.0,
                    [Segment(0.0, 1.0, "x", tr="改"), Segment(1.0, 2.0, "y", tr="改")],
                )
            ]
        )
        n2 = wd2.restore_baseline()
        back2 = handoff.read_segments(wd2.screens)
        check(
            "A3 无屏 text 的屏保留子项原文、只清译文",
            n2 == 2 and [(s.text, s.tr) for s in back2] == [("x", None), ("y", None)],
            str(back2),
        )
        wd3 = WorkDir.at(tmp / "空")
        wd3.ensure()
        try:
            wd3.restore_baseline()
            check("A3 无 screens.json 时抛 FileNotFoundError", False, "没有抛异常")
        except FileNotFoundError:
            ok("A3 无 screens.json 时抛 FileNotFoundError")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_migrate() -> None:
    """旧工作目录一次性迁移:segments.json(+orig/comments) → screens.json。"""
    from jpsub import handoff
    from jpsub.workdir import WorkDir

    tmp = Path(harness.scratch(prefix="wdmigrate-"))
    try:
        # 1) 非长文旧目录:每段一屏;comment 写进 comment.txt;旧文件删除
        wd = WorkDir.at(tmp / "旧普通")
        wd.ensure()
        wd.screens.parent.mkdir(parents=True, exist_ok=True)
        (wd.hidden / "segments.json").write_text(
            json.dumps(
                {
                    "segments": [
                        {"start": 0.0, "end": 1.0, "text": "あ", "tr": "啊"},
                        {"start": 1.0, "end": 2.0, "text": "い"},
                    ],
                    "comment": "旧描述",
                    "long": False,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        got = handoff.read_screens(wd.screens)
        check("A3 迁移:每段一屏 text=段原文", [s.text for s in got] == ["あ", "い"])
        check(
            "A3 迁移:子项保留原译文",
            [(x.text, x.tr) for x in handoff.flatten(got)]
            == [("あ", "啊"), ("い", None)],
        )
        check(
            "A3 迁移:comment 写进 comment.txt",
            wd.comment.read_text(encoding="utf-8") == "旧描述",
        )
        check(
            "A3 迁移:写出 screens.json 并删旧文件",
            wd.screens.is_file()
            and not (wd.hidden / "segments.json").exists()
            and not (wd.hidden / "segments.orig.json").exists(),
        )
        # 已有 comment.txt 时不被旧 comment 覆盖
        wd_c = WorkDir.at(tmp / "旧带comment")
        wd_c.ensure()
        wd_c.comment.write_text("新描述", encoding="utf-8")
        (wd_c.hidden / "segments.json").write_text(
            json.dumps(
                {
                    "segments": [{"start": 0.0, "end": 1.0, "text": "a"}],
                    "comment": "旧描述",
                }
            ),
            encoding="utf-8",
        )
        wd_c.read_screens()
        check(
            "A3 迁移:comment.txt 已存在时不覆盖",
            wd_c.comment.read_text(encoding="utf-8") == "新描述",
        )
        # 2) 长文旧目录:long=true 且有 orig → 每屏一条 orig,子项按重叠归属
        wd2 = WorkDir.at(tmp / "旧长文")
        wd2.ensure()
        (wd2.hidden / "segments.json").write_text(
            json.dumps(
                {
                    "segments": [
                        {"start": 0.0, "end": 0.5, "text": "あ", "tr": "啊"},
                        {"start": 0.5, "end": 1.0, "text": "い", "tr": "咦"},
                        {"start": 1.0, "end": 2.0, "text": "う", "tr": "呜"},
                    ],
                    "comment": None,
                    "long": True,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (wd2.hidden / "segments.orig.json").write_text(
            json.dumps(
                {
                    "segments": [
                        {"start": 0.0, "end": 1.0, "text": "あい"},
                        {"start": 1.0, "end": 2.0, "text": "う"},
                    ],
                    "comment": None,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        got2 = handoff.read_screens(wd2.screens)
        check(
            "A3 迁移:长文每屏=一条 orig 且带 text",
            [s.text for s in got2] == ["あい", "う"],
        )
        check(
            "A3 迁移:长文子项按重叠归属",
            [[(x.text, x.tr) for x in s.segments] for s in got2]
            == [[("あ", "啊"), ("い", "咦")], [("う", "呜")]],
            str([[(x.text, x.tr) for x in s.segments] for s in got2]),
        )
        check(
            "A3 迁移:长文旧文件已删",
            not (wd2.hidden / "segments.orig.json").exists()
            and not (wd2.hidden / "segments.json").exists()
            and not wd2.comment.exists(),
        )
        # 3) 两者都没有:FileNotFoundError
        wd3 = WorkDir.at(tmp / "空")
        wd3.ensure()
        try:
            handoff.read_screens(wd3.screens)
            check(
                "A3 无旧文件时 read_screens 抛 FileNotFoundError", False, "没有抛异常"
            )
        except FileNotFoundError:
            ok("A3 无旧文件时 read_screens 抛 FileNotFoundError")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_regroup() -> None:
    """regroup 边界:无重叠新段自成屏(text=None)、空屏丢弃、子项按开始排序。"""
    from jpsub import handoff
    from jpsub.segment import Segment

    old = [
        handoff.Screen(0.0, 1.0, [Segment(0.0, 1.0, "a")], text="a"),
        handoff.Screen(1.0, 2.0, [Segment(1.0, 2.0, "b")], text="b"),
    ]
    out = handoff.regroup(old, [Segment(1.5, 2.0, "b2"), Segment(5.0, 6.0, "新")])
    check("A3 regroup 空屏丢弃", [s.text for s in out] == ["b", None], str(out))
    check(
        "A3 regroup 无重叠新段自成屏且保留旧屏 text",
        [(s.start, s.end, [x.text for x in s.segments]) for s in out]
        == [(1.0, 2.0, ["b2"]), (5.0, 6.0, ["新"])],
        str(out),
    )
    wrote = handoff.regroup(
        [handoff.Screen(0.0, 2.0, [], text="a")],
        [Segment(1.0, 1.5, "后"), Segment(0.0, 0.5, "前")],
    )
    check(
        "A3 regroup 子项按开始时间排序",
        [x.text for x in wrote[0].segments] == ["前", "后"],
    )


# ---- A3 补充:save_work 落盘 screens.json ----


def check_save_work_screens() -> None:
    """OCR save_work 写 screens.json(每段一屏 text=段原文),不再写 .orig。"""
    from jpsub import handoff, pipeline
    from jpsub.segment import Segment
    from jpsub.workdir import WorkDir

    tmp = Path(harness.scratch(prefix="wdsavework-"))
    try:
        wd = WorkDir.at(tmp / "条目")
        wd.ensure()
        req = pipeline.ExtractRequest(video=tmp / "条目.mp4", work=wd.root, quiet=True)
        first = [Segment(0.0, 1.0, "あ", tr="啊"), Segment(1.0, 2.0, "い")]
        pipeline.save_work(req, first, wd.root, fresh=True)
        check("A3 save_work 写出 screens.json", wd.screens.is_file())
        check(
            "A3 save_work 不写 segments.orig.json",
            not (wd.hidden / "segments.orig.json").exists(),
        )
        before = wd.read_screens()
        check(
            "A3 save_work 每段一屏且 text=段原文",
            [s.text for s in before] == ["あ", "い"]
            and [[x.text for x in s.segments] for s in before] == [["あ"], ["い"]],
        )
        # 重跑同原文段:保留旧译文快照;屏 text 随新原文更新
        second = [Segment(0.0, 1.0, "あ"), Segment(1.0, 2.0, "い")]
        pipeline.save_work(req, second, wd.root, fresh=False)
        after = handoff.flatten(wd.read_screens())
        check(
            "A3 二次 save_work 保留旧译文",
            [(s.text, s.tr) for s in after] == [("あ", "啊"), ("い", None)],
            str(after),
        )
        check(
            "A3 覆盖前备份到 .jpsub/backup",
            bool(wd.backup_names("screens.json")),
        )
        n = wd.restore_baseline()
        check(
            "A3 还原基线回到整屏原文并清译文",
            n == 2
            and [(s.text, s.tr) for s in handoff.read_segments(wd.screens)]
            == [("あ", None), ("い", None)],
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A4:真实目录冒烟(进程内,不开浏览器) ----


def check_smoke() -> None:
    import threading

    from jpsub import edit as edit_mod
    from jpsub import handoff
    from jpsub import home as home_mod
    from jpsub import mask as mask_mod
    from jpsub.workdir import WorkDir

    tmp = Path(harness.scratch(prefix="wdsmoke-"))
    try:
        out = tmp / "output"
        work = out / "条目_sm12345"
        (work / ".jpsub").mkdir(parents=True)
        fx = ROOT / "tests" / "fixtures" / "pipeline_golden"
        for f in ("screens.json", "cache.json", "style.json"):
            (work / ".jpsub" / f).write_bytes((fx / f).read_bytes())
        (work / "info.txt").write_text("标签:动画\n", encoding="utf-8")
        (work / "条目_sm12345.mp4").write_bytes(
            (
                ROOT / "tests" / "fixtures" / "webapp_golden" / "mask" / "clip.mp4"
            ).read_bytes()
        )

        # home 把该目录列为一个条目
        items = home_mod._scan_output(out)
        check(
            "A4 home 列出工作目录",
            [i["name"] for i in items] == ["条目_sm12345"],
            str(items),
        )
        check("A4 home 条目带 crop 字段", "crop" in items[0])

        # edit 读写 screens/style
        e = edit_mod.Editor(work)
        rows = e.rows()
        fx_data = json.loads((fx / "screens.json").read_text(encoding="utf-8"))
        want_src = [s["text"] for sc in fx_data["screens"] for s in sc["segments"]]
        check(
            "A4 edit 读到 screens 的全部子项",
            [r["src"] for r in rows] == want_src,
            f"{len(rows)} 行 vs 期望 {len(want_src)} 行:{[r['src'] for r in rows][:3]}",
        )
        check("A4 edit 读到 style", isinstance(e.save_style(None), dict))
        check("A4 edit 工作目录是 WorkDir", isinstance(e.work, WorkDir))

        # edit 的写路径必须真的能用(保存译文/续翻/格式转换)
        srv = e.app.srv
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            payload = {
                "rows": [
                    {
                        "start": r["start"],
                        "end": r["end"],
                        "src": r["src"],
                        "text": "冒烟译文",
                    }
                    for r in rows
                ]
            }
            st, body = _post(addr, "/save", payload)
            check(
                "A4 edit POST /save 成功",
                st == 200 and body.get("ok") is True,
                f"{st} {body}",
            )
            check(
                "A4 edit POST /save 落盘",
                "冒烟译文"
                in (work / ".jpsub" / "screens.json").read_text(encoding="utf-8"),
            )
            # 新增字幕只填译文、原文留空:原文必须仍为空,不能被译文顶替
            base = [
                {
                    "start": r["start"],
                    "end": r["end"],
                    "src": r["src"],
                    "text": "冒烟译文",
                }
                for r in rows
            ]
            st, body = _post(
                addr,
                "/save",
                {
                    "rows": [
                        *base,
                        {"start": 90.0, "end": 91.0, "src": "", "text": "仅译文"},
                    ]
                },
            )
            saved = handoff.read_segments(work / ".jpsub" / "screens.json")
            added = [x for x in saved if x.text == ""]
            check(
                "A4 只填译文的新增行原文保持为空",
                st == 200
                and body.get("ok") is True
                and added
                and all(x.tr == "仅译文" for x in added)
                and not any(x.text == "仅译文" for x in saved),
                str([(x.text, x.tr) for x in saved])[-200:],
            )
            # 续翻:用桩替掉真实翻译(不联网、不花额度),只钉「请求里的 work 是 Path」
            seen: list = []
            real_translate = edit_mod.pipeline.translate
            edit_mod.pipeline.translate = lambda req: (seen.append(req), 0)[1]
            try:
                st, body = _post(addr, "/translate", {"long": False, "force": False})
                for _ in range(50):  # 后台线程
                    if seen:
                        break
                    time.sleep(0.05)
            finally:
                edit_mod.pipeline.translate = real_translate
            check(
                "A4 edit POST /translate 受理",
                st == 200 and body.get("ok") is True,
                f"{st} {body}",
            )
            check(
                "A4 续翻请求的 work 是 Path",
                bool(seen) and isinstance(seen[0].work, Path),
                str(seen),
            )
            # 取消勾选「长文」必须作为显式 False 传下去,否则 settings.TAG_LONG
            # 标签会把长文重新打开(见 pipeline.translate 的三态判定)
            check(
                "A4 取消勾选长文按显式 False 传给 pipeline",
                bool(seen) and seen[0].long is False,
                str(seen),
            )
            # 页面没动过「长文」勾选框时请求里不带 long(见 edit.js 的 longTouched):
            # 服务端必须给 None,否则 TAG_LONG 的标签自动启用会被默认未勾压掉
            seen.clear()
            edit_mod.pipeline.translate = lambda req: (seen.append(req), 0)[1]
            try:
                st, body = _post(addr, "/translate", {"force": False})
                for _ in range(50):  # 后台线程
                    if seen:
                        break
                    time.sleep(0.05)
            finally:
                edit_mod.pipeline.translate = real_translate
            check(
                "A4 请求不带 long 时交给 TAG_LONG 判定",
                st == 200 and bool(seen) and seen[0].long is None,
                f"{st} {body} {seen}",
            )
            st, body = _post(addr, "/conv", {"file": ".jpsub/screens.json"})
            check(
                "A4 edit POST /conv 拒绝非字幕扩展名",
                st == 200 and body.get("ok") is False,
                f"{st} {body}",
            )
            bcc = work / "冒烟.bcc"
            bcc.write_text("", encoding="utf-8")
            st, body = _post(addr, "/conv", {"file": str(bcc)})
            check(
                "A4 edit POST /conv .bcc→.ass 不再 AttributeError",
                st == 200 and "parent" not in str(body.get("err", "")),
                f"{st} {body}",
            )
        finally:
            srv.shutdown()
            srv.server_close()

        # mask 定位 masks.json 与备份目录
        masks = work / ".jpsub" / "masks.json"
        masks.write_text('{"items": []}', encoding="utf-8")
        p = mask_mod.Picker(work / "条目_sm12345.mp4", masks, WorkDir.at(work))
        check("A4 mask 工作目录正确", p.work.root == work, str(p.work))
        p.work.backup(masks, name="冒烟")
        check(
            "A4 mask 备份落在 .jpsub/backup",
            (work / ".jpsub" / "backup" / "冒烟.tar.gz").is_file(),
        )
        port = p.app.srv.server_address[1]
        p.app.srv.server_close()
        import socket

        with socket.socket() as sock:
            sock.settimeout(0.5)
            check(
                "A4 服务已关闭",
                sock.connect_ex(("127.0.0.1", port)) != 0,
                f"端口 {port} 仍可连",
            )
        _ = threading  # 冒烟不并发
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A7:归档与反归档 ----


def check_archive() -> None:
    """归档:删视频(含产物)、保留其余工作文件、移到 output/archive/;反归档移回。

    主页 /archive /unarchive 与列表折叠共用同一套 WorkDir.archive()/unarchive()。
    """
    import os
    import threading
    import urllib.request

    from jpsub import home as home_mod
    from jpsub import utils
    from jpsub.workdir import ARCHIVE_DIR, WorkDir

    tmp = Path(harness.scratch(prefix="wdarchive-"))
    old_log = os.environ.get("JPSUB_LOG_DIR")
    os.environ["JPSUB_LOG_DIR"] = str(tmp / "logs")  # 别写进项目根 logs/
    # 护栏:验收全程不许动真实 output/archive/(曾经因为归档路径取项目根,把临时
    # 条目移进了真实归档区,留下「条目_sm1」这种垃圾)
    real_arch = WorkDir.archive_root().root
    real_before = (
        sorted(p.name for p in real_arch.iterdir()) if real_arch.is_dir() else None
    )
    try:
        out = tmp / "output"
        work = out / "条目_sm1"
        (work / ".jpsub").mkdir(parents=True)
        (work / ".jpsub" / "screens.json").write_text(
            '{"screens": []}', encoding="utf-8"
        )
        (work / "info.txt").write_text("标签:动画\n", encoding="utf-8")
        (work / "条目_sm1.ass").write_text("[Script Info]\n", encoding="utf-8")
        (work / "条目_sm1.mp4").write_bytes(b"v")
        (work / "条目_sm1.masked.mp4").write_bytes(b"m")  # 产物也是视频,一并删
        (work / "sub").mkdir()
        (work / "sub" / "保留.mp4").write_bytes(b"s")  # 只删顶层:子目录里的不动
        (out / "条目_sm1.webm").write_bytes(b"r")  # output 根下的散视频也不动

        wd = WorkDir.at(work)
        check("A7 未归档时 is_archived 为假", not wd.is_archived())
        removed = wd.archive()
        dest = out / ARCHIVE_DIR / "条目_sm1"
        check(
            "A7 归档删掉全部视频(含打码产物)",
            sorted(p.name for p in removed) == ["条目_sm1.masked.mp4", "条目_sm1.mp4"],
            str([p.name for p in removed]),
        )
        check("A7 归档移到 output/archive/", dest.is_dir() and not work.exists())
        check(
            "A7 归档保留字幕与内部文件",
            (dest / "条目_sm1.ass").is_file()
            and (dest / ".jpsub" / "screens.json").is_file()
            and (dest / "info.txt").is_file(),
        )
        check(
            "A7 归档目录里没有视频",
            not any(
                p.suffix.lower() in utils.VID_EXTS
                for p in dest.iterdir()
                if p.is_file()
            ),
        )
        check(
            "A7 只删顶层:子目录视频与 output 根散视频都保留",
            (dest / "sub" / "保留.mp4").is_file() and (out / "条目_sm1.webm").is_file(),
        )
        check("A7 归档后 is_archived 为真", WorkDir.at(dest).is_archived())
        try:
            WorkDir.at(dest).archive()
            check("A7 已归档的再归档报错", False)
        except ValueError:
            ok("A7 已归档的再归档报错")
        # 归档区已有同名目录:不覆盖
        (out / "条目_sm1").mkdir()
        (out / "条目_sm1" / "条目_sm1.mp4").write_bytes(b"v2")
        try:
            WorkDir.at(out / "条目_sm1").archive()
            check("A7 归档区同名不覆盖", False)
        except FileExistsError:
            check(
                "A7 归档区同名不覆盖(原目录与视频都在)",
                (out / "条目_sm1" / "条目_sm1.mp4").is_file() and dest.is_dir(),
            )
        try:
            WorkDir.at(dest).unarchive()
            check("A7 反归档同名不覆盖", False)
        except FileExistsError:
            check(
                "A7 反归档同名不覆盖(归档目录仍在)",
                dest.is_dir() and (out / "条目_sm1" / "条目_sm1.mp4").is_file(),
            )
        shutil.rmtree(out / "条目_sm1")
        (out / "条目_sm1.webm").unlink()  # 散视频已验过,清掉免得干扰下面的列表断言

        # 列表:归档条目带 archived 与 archive/<名> 列表名,归档区本身不是条目
        items = home_mod._scan_output(out)
        check(
            "A7 列表标记归档条目",
            [
                (i["name"], bool(i.get("archived")), i["id"], i["video"], i["work"])
                for i in items
            ]
            == [("条目_sm1", True, f"{ARCHIVE_DIR}/条目_sm1", False, True)],
            str(items),
        )

        # 列表名:只放行 archive/<名>,归档区本身与更深层/穿越都拒
        check(
            "A7 列表名 archive/<名> 可用",
            home_mod._work_of_name(out, f"{ARCHIVE_DIR}/条目_sm1") == dest,
        )
        for bad in (ARCHIVE_DIR, f"{ARCHIVE_DIR}/a/b", "../archive/x"):
            p = home_mod._work_of_name(out, bad)
            check(
                f"A7 列表名拒绝 {bad!r}",
                p.parent == out and not p.exists(),
                str(p),
            )

        # 端点往返:/unarchive 移回、/archive 再归档、/list 反映状态
        h = home_mod.Home(out)
        srv = h.srv
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(
            target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
        ).start()
        try:
            st, body = _post(addr, "/unarchive", {"name": f"{ARCHIVE_DIR}/条目_sm1"})
            check(
                "A7 POST /unarchive 移回 output/",
                st == 200 and body.get("ok") is True and (out / "条目_sm1").is_dir(),
                f"{st} {body}",
            )
            check("A7 反归档后归档区空了", not dest.exists())
            # 有任务在写这个目录时不许归档(归档会把目录移走,任务随后写的还是旧路径)
            h.jobs.append(
                {
                    "proc": None,
                    "inline": True,
                    "desc": "内联",
                    "st": "run",
                    "label": "条目_sm1 翻译",
                    "line": "",
                    "show": False,
                    "argv": [str(out / "条目_sm1")],
                }
            )
            st, body = _post(addr, "/archive", {"name": "条目_sm1"})
            check(
                "A7 该条目有任务在跑时拒绝归档",
                st == 200
                and body.get("ok") is False
                and "任务" in str(body.get("err")),
                f"{st} {body}",
            )
            check("A7 被拒时目录没被移走", (out / "条目_sm1").is_dir())
            h.jobs[-1]["st"] = "done"
            st, body = _post(addr, "/archive", {"name": "条目_sm1"})
            check(
                "A7 POST /archive 归档回去",
                st == 200
                and body.get("ok") is True
                and body.get("n") == 0
                and dest.is_dir(),
                f"{st} {body}",
            )
            st, body = _post(addr, "/archive", {"name": "不存在"})
            check(
                "A7 POST /archive 缺工作目录报错",
                st == 200 and body.get("ok") is False and bool(body.get("err")),
                f"{st} {body}",
            )
            st, body = _post(addr, "/unarchive", {"name": "条目_sm1"})
            check(
                "A7 POST /unarchive 未归档的报错",
                st == 200 and body.get("ok") is False and bool(body.get("err")),
                f"{st} {body}",
            )
            with urllib.request.urlopen(addr + "/list", timeout=30) as r:
                listed = json.loads(r.read().decode("utf-8"))["items"]
            check(
                "A7 GET /list 归档条目带 archived 与 id",
                [(i["id"], i.get("archived")) for i in listed]
                == [(f"{ARCHIVE_DIR}/条目_sm1", True)],
                str(listed),
            )
            st, body = _post(
                addr, "/job/translate", {"name": f"{ARCHIVE_DIR}/条目_sm1"}
            )
            check(
                "A7 归档条目不能跑任务",
                st == 200
                and body.get("ok") is False
                and "归档" in str(body.get("err")),
                f"{st} {body}",
            )
            (out / "条目_sm1.webm").write_bytes(b"r")
            st, body = _post(addr, "/del", {"name": f"{ARCHIVE_DIR}/条目_sm1"})
            check(
                "A7 删归档条目不动 output 根散视频",
                st == 200
                and body.get("ok") is True
                and not dest.exists()
                and (out / "条目_sm1.webm").is_file(),
                f"{st} {body}",
            )
        finally:
            srv.shutdown()
            srv.server_close()

        # CLI 子命令:条目名与路径两种给法(临时 output 根:patch output_root)
        from jpsub import cli as cli_mod

        cw = out / "条目_cli"
        (cw / ".jpsub").mkdir(parents=True)
        (cw / ".jpsub" / "screens.json").write_text('{"screens": []}', encoding="utf-8")
        (cw / "条目_cli.mp4").write_bytes(b"v")
        cdest = out / ARCHIVE_DIR / "条目_cli"
        orig_root = WorkDir.output_root
        WorkDir.output_root = classmethod(lambda cls: WorkDir(out))
        try:
            cli_mod.run(["archive", "条目_cli"])
            check(
                "A7 CLI archive 按条目名归档(删顶层视频、留工作文件)",
                cdest.is_dir()
                and not cw.exists()
                and (cdest / ".jpsub" / "screens.json").is_file()
                and not (cdest / "条目_cli.mp4").exists(),
                str([p.name for p in out.iterdir()]),
            )
            cli_mod.run(["unarchive", "条目_cli"])
            check("A7 CLI unarchive 按条目名移回", cw.is_dir() and not cdest.exists())
            cli_mod.run(["archive", str(cw)])
            check("A7 CLI archive 按路径归档", cdest.is_dir() and not cw.exists())
            cli_mod.run(["unarchive", str(cdest)])
            check("A7 CLI unarchive 按路径移回", cw.is_dir() and not cdest.exists())
            cli_mod.run(["archive", str(cw)])
            try:
                cli_mod.run(["archive", str(cdest)])
                check("A7 CLI 已归档再归档报错", False)
            except SystemExit as e:
                check("A7 CLI 已归档再归档报错", "已在归档里" in str(e), str(e))
            try:
                cli_mod.run(["archive", "不存在的条目"])
                check("A7 CLI 找不到工作目录报错", False)
            except SystemExit as e:
                check("A7 CLI 找不到工作目录报错", "找不到" in str(e), str(e))
        finally:
            WorkDir.output_root = orig_root
        real_after = (
            sorted(p.name for p in real_arch.iterdir()) if real_arch.is_dir() else None
        )
        check(
            "A7 验收不写真实 output/archive",
            real_before == real_after,
            f"{real_before} -> {real_after}",
        )
    finally:
        if old_log is None:
            os.environ.pop("JPSUB_LOG_DIR", None)
        else:
            os.environ["JPSUB_LOG_DIR"] = old_log
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A5:文档 ----


def check_docs() -> None:
    idx = src("AGENTS.md")
    check(
        "A5 AGENTS.md 的 Docs Index 列出工作目录页",
        "- 工作目录.md" in idx and "- 01-工作目录与权威数据.md" in idx,
    )
    check(
        "A5 工作目录参考页存在",
        (ROOT / "docs" / "reference" / "工作目录.md").is_file(),
    )
    cl = src("CHANGELOG.md")
    check("A5 CHANGELOG 记录 workdir", "workdir" in cl or "WorkDir" in cl)


# ---- A6:编译与回归 ----


def check_regression() -> None:
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "py_compile",
            *map(str, sorted((ROOT / "jpsub").glob("*.py"))),
        ],
        capture_output=True,
        text=True,
    )
    check("A6 py_compile 全部模块", r.returncode == 0, r.stderr[-300:])
    check(
        "A6 verify_pipeline.py 由 precommit 映射驱动",
        (ROOT / "tests" / "verify_pipeline.py").is_file()
        and bool(harness.triggers("verify_pipeline.py")),
        "脚本不存在或映射缺失",
    )


def main() -> int:
    only = None
    argv = sys.argv[1:]
    if "--only" in argv:
        only = argv[argv.index("--only") + 1]
    groups = {
        "interface": [check_interface, check_isolation],
        "removed": [check_removed],
        "golden": [
            check_golden,
            check_baseline,
            check_migrate,
            check_regroup,
            check_save_work_screens,
        ],
        "smoke": [check_smoke],
        "archive": [check_archive],
        "docs": [check_docs],
        "regression": [check_regression],
    }
    if only and only not in groups:  # 未知分组不能静默跑 0 项报通过
        print(f"错误:--only 未知分组 {only!r}(可选:{'、'.join(groups)})")
        return 2
    for name, fns in groups.items():
        if only and name != only:
            continue
        for fn in fns:
            fn()
    print(f"\n通过 {passed} 项,失败 {failed} 项")
    if failures:
        print("  失败:" + "、".join(failures))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
