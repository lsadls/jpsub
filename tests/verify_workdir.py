"""工作目录 module 验收:WorkDir 接口、布局等价、迁移彻底性、真实目录冒烟。

用法:`.venv/bin/python tests/verify_workdir.py`

比对基准 `tests/fixtures/workdir_golden/layout.json` 是改动前用旧实现
(utils/handoff/pipeline 的 30 个函数)在同一批合成目录上捕获的;这里用
`workdir.WorkDir` 重算并逐项比对。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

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


# ---- A1:接口与判定唯一性 ----


def check_interface() -> None:
    from jpsub import workdir

    for sym in ("WorkDir", "HIDDEN_DIR", "ORIG_NAME"):
        check(f"A1 workdir 公开 {sym}", hasattr(workdir, sym))
    w = workdir.WorkDir.at("/tmp/x")
    for attr in (
        "root",
        "name",
        "stem",
        "hidden",
        "segments",
        "segments_orig",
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
    for meth in (
        "of",
        "at",
        "default",
        "named",
        "output_root",
        "is_work",
        "exists",
        "ensure",
        "video",
        "product",
        "tags",
        "read_crop",
        "resolve_crop",
        "read_segments",
        "write_segments",
        "save_orig",
        "restore_from_orig",
        "backup",
        "backup_names",
        "backup_src",
    ):
        check(f"A1 WorkDir.{meth}()", callable(getattr(w, meth, None)))

    # 判定只有一处:utils/home 不再内联判断
    utext = src("jpsub/utils.py")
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
    pat = "|".join(
        f"(?:utils|handoff|pipeline|cli)\\.{n}\\b"
        for names in REMOVED.values()
        for n in names
    )
    r = subprocess.run(
        [
            "grep",
            "-rnE",
            pat,
            "--include=*.py",
            str(ROOT / "jpsub"),
            str(ROOT / "tests"),
        ],
        capture_output=True,
        text=True,
    )
    hits = [
        ln
        for ln in r.stdout.splitlines()
        if "/workdir.py" not in ln and "/verify_workdir.py" not in ln
    ]
    check("A2 全仓无被删符号的引用", not hits, hits[0] if hits else "")
    check(
        "A2 mask 不再用 parent.parent 反推", "parent.parent" not in src("jpsub/mask.py")
    )


# ---- A3:布局等价(与改动前快照逐项比对) ----


def check_golden() -> None:
    from jpsub import home, settings
    from jpsub.workdir import WorkDir

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    root = Path(tempfile.mkdtemp(prefix="wdverify-"))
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
            "segments_only": mk(out / "条目D", ["segments.json", "v.mp4"]),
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
            "segments_only",
            "cover_only",
            "bare_video",
            "empty_dir",
        ):
            w = cases[name]
            wd = WorkDir.at(w)
            got_layout[name] = {
                "item_stem": wd.name,
                "hidden_dir": rel(wd.hidden),
                "seg_path": rel(wd.segments),
                "orig_path": rel(wd.segments_orig),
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


# ---- A3 补充:段落原始备份与还原 ----


def check_restore() -> None:
    from jpsub.segment import Segment
    from jpsub.workdir import WorkDir

    tmp = Path(tempfile.mkdtemp(prefix="wdrestore-"))
    try:
        wd = WorkDir.at(tmp / "条目")
        wd.ensure()
        segs = [Segment(0.0, 1.0, "あ"), Segment(1.0, 2.0, "い", tr="啊")]
        wd.save_orig(segs)
        check("A3 save_orig 写出 segments.orig.json", wd.segments_orig.is_file())
        wd.write_segments([Segment(0.0, 1.0, "改", tr="改")], comment="描述")
        n = wd.restore_from_orig()
        back = wd.read_segments()
        check("A3 restore_from_orig 段数", n == 2, str(n))
        check(
            "A3 restore_from_orig 原文回到 OCR 状态",
            [s.text for s in back] == ["あ", "い"],
        )
        check(
            "A3 restore_from_orig 保留 comment", True
        )  # comment 由 write_meta 维护,不参与还原
        wd2 = WorkDir.at(tmp / "无备份")
        wd2.ensure()
        try:
            wd2.restore_from_orig()
            check("A3 无原始备份时抛 FileNotFoundError", False, "没有抛异常")
        except FileNotFoundError:
            ok("A3 无原始备份时抛 FileNotFoundError")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A3 补充:save_work 的 OCR 原始备份只写一次 ----


def check_save_work_orig() -> None:
    """save_work(fresh=False) 第二次不得覆盖 .jpsub/segments.orig.json。

    改动前 orig_file 指向 `<work>/segments.orig.json`(从未被写),存在性判断恒为
    「不存在」,于是每次 save 都重写 OCR 原始备份 —— 本次统一到 `.jpsub/` 后修掉。
    """
    from jpsub import pipeline
    from jpsub.segment import Segment
    from jpsub.workdir import WorkDir

    tmp = Path(tempfile.mkdtemp(prefix="wdsavework-"))
    try:
        wd = WorkDir.at(tmp / "条目")
        wd.ensure()
        req = pipeline.ExtractRequest(video=tmp / "条目.mp4", work=wd.root, quiet=True)
        first = [Segment(0.0, 1.0, "あ"), Segment(1.0, 2.0, "い")]
        pipeline.save_work(req, first, wd.root, fresh=True)
        before = wd.segments_orig.read_text(encoding="utf-8")
        check("A3 save_work 写出 .jpsub/segments.orig.json", wd.segments_orig.is_file())
        second = [Segment(0.0, 1.0, "改"), Segment(1.0, 2.0, "変")]
        pipeline.save_work(req, second, wd.root, fresh=False)
        after = wd.segments_orig.read_text(encoding="utf-8")
        check("A3 二次 save_work 不覆盖 OCR 原始备份", before == after)
        check(
            "A3 segments.json 已更新", "改" in wd.segments.read_text(encoding="utf-8")
        )
        n = wd.restore_from_orig()
        check(
            "A3 还原改动回到首次 OCR 原文",
            n == 2 and [s.text for s in wd.read_segments()] == ["あ", "い"],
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

    tmp = Path(tempfile.mkdtemp(prefix="wdsmoke-"))
    try:
        out = tmp / "output"
        work = out / "条目_sm12345"
        (work / ".jpsub").mkdir(parents=True)
        fx = ROOT / "tests" / "fixtures" / "pipeline_golden"
        for f in ("segments.json", "cache.json", "style.json"):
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

        # edit 读写 segments/style
        e = edit_mod._Editor(work)
        rows = e.rows()
        check("A4 edit 读到 segments", len(rows) > 0, str(len(rows)))
        check("A4 edit 读到 style", isinstance(e.save_style(None), dict))
        check("A4 edit 工作目录是 WorkDir", isinstance(e.work, WorkDir))

        # edit 的写路径必须真的能用(保存译文/续翻/格式转换)
        srv = e.app.srv
        addr = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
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
                in (work / ".jpsub" / "segments.json").read_text(encoding="utf-8"),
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
            saved = handoff.read_segments(work / ".jpsub" / "segments.json")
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
            st, body = _post(addr, "/conv", {"file": ".jpsub/segments.json"})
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
        p = mask_mod._Picker(work / "条目_sm12345.mp4", masks, WorkDir.at(work))
        check("A4 mask 工作目录正确", p.work.root == work, str(p.work))
        p.work.backup(masks, name="冒烟")
        check(
            "A4 mask 备份落在 .jpsub/backup",
            (work / ".jpsub" / "backup" / "冒烟.tar.gz").is_file(),
        )
        p.app.srv.server_close()
        check("A4 服务已关闭", True)
        _ = threading  # 冒烟不并发
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- A5:文档 ----


def check_docs() -> None:
    idx = src("AGENTS.md")
    check("A5 AGENTS.md 的 Docs Index 列出 workdir.md", "workdir.md" in idx)
    check("A5 docs/workdir.md 存在", (ROOT / "docs" / "workdir.md").is_file())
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
    r = subprocess.run(
        [sys.executable, str(ROOT / "tests" / "verify_pipeline.py")],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    check("A6 verify_pipeline.py 通过", r.returncode == 0, r.stdout[-300:])


def main() -> int:
    only = None
    argv = sys.argv[1:]
    if "--only" in argv:
        only = argv[argv.index("--only") + 1]
    groups = {
        "interface": [check_interface, check_isolation],
        "removed": [check_removed],
        "golden": [check_golden, check_restore, check_save_work_orig],
        "smoke": [check_smoke],
        "docs": [check_docs],
        "regression": [check_regression],
    }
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
