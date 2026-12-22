"""smoke:投稿路径使用本地 jpsub.bili,不再依赖 biliup Python 包。

阻断 biliup 模块后导入 jpsub.upload —— 若仍引用 biliup 则本测试失败。
同时断言裁剪保留项存在、裁剪项已移除(与 tests/verify_bili_vendor.py 的
AST 对拍互补:这里验运行时导入面,那里验源码等价性)。

运行:python -m unittest tests.verify_upload_local
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

_SAVED = {
    k: sys.modules.get(k)
    for k in ("biliup", "biliup.plugins", "biliup.plugins.bili_webup")
}
sys.modules["biliup"] = None  # type: ignore[assignment]

from jpsub import bili, upload


class UploadLocalTest(unittest.TestCase):
    def test_uses_local_bili(self):
        self.assertIs(upload.BiliBili, bili.BiliBili, "upload 未使用本地 BiliBili")
        self.assertIs(upload.Data, bili.Data, "upload 未使用本地 Data")
        self.assertFalse(hasattr(upload, "_require_biliup"), "_require_biliup 未移除")

    # 保留/裁剪了哪些符号是 vendored 清单的事,由 tests/verify_bili_vendor.py 的
    # RETAINED/REMOVED AST 比对覆盖,这里不再列一遍 hasattr 清单(两处会各自漂移)


class DelayTest(unittest.TestCase):
    """定时发布:短延迟不得被静默丢弃(旧实现走 bili.Data.delay_time,只认 >7200 秒)。"""

    def test_short_delay_is_kept(self):
        import time as _t

        d = bili.Data()
        before = int(_t.time())
        dtime = upload.apply_delay(d, 3600)
        self.assertTrue(dtime, "3600 秒的定时被丢弃了")
        self.assertEqual(d.dtime, dtime, "未写进 data.dtime")
        self.assertGreaterEqual(dtime, before + 3600)
        self.assertLessEqual(dtime, before + 3600 + 5)

    def test_zero_delay_means_immediate(self):
        d = bili.Data()
        self.assertEqual(upload.apply_delay(d, 0), 0)
        self.assertIsNone(d.dtime, "0 应表示立即发布")

    def test_report_delay_only_reports(self):
        """提交前只报「定时距提交还剩多少秒」,不得改动用户选的定时。

        B 站 提交接口对定时的真实下限没有公开文档,代码不替人设门槛:上传耗时吃掉多少
        余量如实打出来,由人判断(2026-12-13 sm39570116 那次只剩 7194 秒后被拒)。
        """
        import contextlib
        import io
        from unittest import mock

        d = bili.Data()
        with mock.patch.object(upload.time, "time", return_value=1_000_000.0):
            dtime = upload.apply_delay(d, 7200)
        buf = io.StringIO()
        with (
            mock.patch.object(upload.time, "time", return_value=1_000_006.0),
            contextlib.redirect_stdout(buf),
        ):
            upload.report_delay(dtime)
        self.assertEqual(d.dtime, dtime, "报数不该改稿件的定时")
        # 只钉「报出的余秒数 = 定时 - 当前时间」,不钉中文文案
        self.assertIn(str(dtime - 1_000_006), buf.getvalue())

    def test_report_delay_ignores_immediate(self):
        """0 = 立即发布,提交前不该报定时余量。"""
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            upload.report_delay(0)
        self.assertEqual(out.getvalue(), "", "立即发布不该有定时提示")


class ReuploadTest(unittest.TestCase):
    """已投稿(upload.json 存在)默认拦截;force(页面弹窗确认后)放行并先备份旧记录。"""

    def _work(self):
        import json

        work = Path(harness.scratch(prefix="upagain-")) / "条目U"
        work.mkdir()
        (work / "upload.json").write_text(
            json.dumps({"bvid": "BV1old", "aid": 1, "time": "2026-01-01"}),
            encoding="utf-8",
        )
        return work

    def test_guard_without_force(self):
        import shutil

        work = self._work()
        try:
            with self.assertRaises(SystemExit) as cm:
                upload.upload(work)
            self.assertIn("--force", str(cm.exception), "拦截提示未给出重投办法")
            self.assertTrue((work / "upload.json").is_file(), "拦截不该动旧记录")
        finally:
            shutil.rmtree(work.parent, ignore_errors=True)

    def test_force_backs_up_and_continues(self):
        """force=True 不拦截:先备份旧 upload.json,再继续走后续步骤(这里卡在未登录)。"""
        import shutil
        from unittest import mock

        work = self._work()
        try:
            with (
                mock.patch.object(upload, "cookie_doc", return_value=None),
                self.assertRaises(SystemExit) as cm,
            ):
                upload.upload(work, force=True)
            self.assertIn("未登录", str(cm.exception), "force 仍被旧记录拦住")
            backups = list((work / ".jpsub" / "backup").glob("*.tar.gz"))
            self.assertTrue(backups, "重投前未备份旧 upload.json")
        finally:
            shutil.rmtree(work.parent, ignore_errors=True)


class ComposeTitleTest(unittest.TestCase):
    """最终标题:前缀直接拼(不 trim),标题缺省用 info 原标题,截 80 字。"""

    def test_prefix_appended(self):
        self.assertEqual(
            upload.compose_title("标题", "原标题", "[搬运] "), "[搬运] 标题"
        )

    def test_prefix_not_trimmed(self):
        self.assertEqual(upload.compose_title("标题", "原标题", " "), " 标题")

    def test_empty_title_falls_back_to_orig(self):
        self.assertEqual(upload.compose_title("", "原标题", ""), "原标题")
        self.assertEqual(upload.compose_title(None, "原标题", "[搬运]"), "[搬运]原标题")

    def test_truncated_to_80(self):
        self.assertEqual(len(upload.compose_title("x" * 100, "", "")), 80)
        self.assertEqual(len(upload.compose_title("x" * 100, "", "[搬运] ")), 80)


class UploadPrefixTest(unittest.TestCase):
    """标题前缀必须落到 .env(页面标着「保存后长期有效」),只改运行时变量会重启即丢。"""

    def test_save_prefix_persists(self):
        from pathlib import Path
        from unittest import mock

        from jpsub import settings

        tmp = Path(harness.scratch(prefix="uprefix-"))
        env = tmp / ".env"
        env.write_text(
            'UPLOAD_PREFIX = ""  # 投稿标题前缀\nOTHER = "keep"\n', encoding="utf-8"
        )
        old = settings.UPLOAD_PREFIX
        try:
            with mock.patch.object(settings, "env_path", return_value=env):
                upload.save_prefix("[搬运]")
            text = env.read_text(encoding="utf-8")
            self.assertIn('UPLOAD_PREFIX = "[搬运]"', text, "未写进 .env")
            self.assertIn("# 投稿标题前缀", text, "原有行尾注释被抹掉")
            self.assertIn('OTHER = "keep"', text, "其他键被改动")
            self.assertEqual(upload.load_prefix(), "[搬运]", "进程内未立即生效")
        finally:
            settings.UPLOAD_PREFIX = old
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)


class BuildMetaTest(unittest.TestCase):
    """简介 = 标题/原作者/时间/URL + 原简介,不含标签行;
    标签字段(投稿 tag)与简介互不污染。"""

    def _work(self, tags_line: str) -> object:
        from pathlib import Path

        work = Path(harness.scratch(prefix="upmeta-"))
        text = (
            "https://www.nicovideo.jp/watch/sm9\n"
            "原标题:测试标题\n"
            "原作者:某人\n"
            "投稿时间:2026-01-01\n"
            "原简介:简介第一行\n原简介第二行\n"
            f"{tags_line}"
        )
        (work / "info.txt").write_text(text, encoding="utf-8")
        return work

    def test_desc_excludes_tags_line(self):
        import shutil
        from unittest import mock

        from jpsub import settings

        work = self._work("标签:测试,搬运\n")
        try:
            # 标签组/兜底清空:这一项只钉简介与 info 标签行的关系
            with (
                mock.patch.object(settings, "UPLOAD_TAG_GROUP", ""),
                mock.patch.object(settings, "UPLOAD_TAGS", ""),
            ):
                meta = upload.build_meta(work)
            self.assertNotIn("标签:", meta["desc"], meta["desc"])
            self.assertFalse(meta["desc"].endswith("\n"), meta["desc"])
            self.assertIn("原标题:测试标题", meta["desc"])
            self.assertIn("简介第一行\n原简介第二行", meta["desc"])
            self.assertEqual(meta["tags"], "", "默认不用 info 原标签,不该被简介污染")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_no_tags_line_when_no_tags(self):
        import shutil

        work = self._work("")
        try:
            meta = upload.build_meta(work)
            self.assertNotIn("标签:", meta["desc"], meta["desc"])
            self.assertFalse(meta["desc"].endswith("\n"), meta["desc"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


class TagSourceTest(unittest.TestCase):
    """投稿标签来源:手写 > 标签组 > UPLOAD_TAGS > info 原标签(仅 USE_INFO_TAGS 开时)。"""

    def setUp(self):
        from unittest import mock

        from jpsub import settings

        self._settings = settings
        self._patches = [
            mock.patch.object(settings, "UPLOAD_TAG_GROUPS", {}),
            mock.patch.object(settings, "UPLOAD_TAG_GROUP", ""),
            mock.patch.object(settings, "UPLOAD_TAGS", ""),
            mock.patch.object(settings, "UPLOAD_USE_INFO_TAGS", False),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()

    def test_default_ignores_info_tags(self):
        self.assertEqual(upload.pick_tags("原A,原B"), [], "默认不该沿用 info 原标签")

    def test_use_info_tags_restores_old_behaviour(self):
        self._settings.UPLOAD_USE_INFO_TAGS = True
        self.assertEqual(upload.pick_tags("原A,原B"), ["原A", "原B"])
        self._settings.UPLOAD_TAGS = "兜底1,兜底2"
        self.assertEqual(upload.pick_tags(""), ["兜底1", "兜底2"], "原标签空时没回兜底")

    def test_group_beats_upload_tags(self):
        self._settings.UPLOAD_TAG_GROUPS = {"拓也": "拓也 AI拓也 例のアレ"}
        self._settings.UPLOAD_TAG_GROUP = "拓也"
        self._settings.UPLOAD_TAGS = "兜底"
        self._settings.UPLOAD_USE_INFO_TAGS = True
        self.assertEqual(upload.pick_tags("原A"), ["拓也", "AI拓也", "例のアレ"])

    def test_explicit_group_overrides_default(self):
        self._settings.UPLOAD_TAG_GROUPS = {"甲": ["甲1", "甲2"], "乙": "乙1、乙2"}
        self._settings.UPLOAD_TAG_GROUP = "甲"
        self.assertEqual(upload.pick_tags("", "乙"), ["乙1", "乙2"])

    def test_unknown_group_errors(self):
        self._settings.UPLOAD_TAG_GROUPS = {"甲": "甲1"}
        with self.assertRaises(SystemExit) as cm:
            upload.pick_tags("", "不存在")
        self.assertIn("标签组不存在", str(cm.exception))

    def test_upload_tags_fallback(self):
        self._settings.UPLOAD_TAGS = "兜底1,兜底2"
        self.assertEqual(upload.pick_tags("原A"), ["兜底1", "兜底2"])

    def test_split_separators(self):
        self.assertEqual(
            upload.split_tags("甲,乙、丙 丁　戊"), ["甲", "乙", "丙", "丁", "戊"]
        )
        self.assertEqual(upload.split_tags(None), [])

    def test_meta_exposes_groups_for_popup(self):
        import shutil
        from pathlib import Path

        self._settings.UPLOAD_TAG_GROUPS = {"拓也": "拓也,AI拓也"}
        self._settings.UPLOAD_TAG_GROUP = "拓也"
        work = Path(harness.scratch(prefix="uptagmeta-"))
        (work / "info.txt").write_text(
            "https://www.nicovideo.jp/watch/sm9\n原标题:t\n标签:原A\n", encoding="utf-8"
        )
        try:
            meta = upload.build_meta(work)
            self.assertEqual(meta["tags"], "拓也, AI拓也")
            self.assertEqual(meta["tag_group"], "拓也")
            self.assertEqual(
                meta["tag_groups"], [{"name": "拓也", "tags": "拓也, AI拓也"}]
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)


class TagHandedToDataTest(unittest.TestCase):
    """投稿提交时真正塞进 Data.tag 的标签:手写 > --tag-group > 默认组,原标签不用。"""

    class _FakeBili:
        last: object = None

        def __init__(self, data):
            self.data = data
            TagHandedToDataTest._FakeBili.last = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, *a):
            pass

        def upload_file(self, *a):
            return {"cid": 1, "filename": "x"}

        def cover_up(self, *a):
            return "http://x"

        def submit(self, *a):
            return {"code": 0, "data": {"bvid": "BV1new", "aid": 2}}

    def _run(self, **kw):
        import shutil
        from unittest import mock

        from jpsub import settings

        work = Path(harness.scratch(prefix="uptagdata-"))
        (work / "info.txt").write_text(
            "https://www.nicovideo.jp/watch/sm9\n原标题:t\n标签:原A,原B\n",
            encoding="utf-8",
        )
        try:
            with (
                mock.patch.object(
                    settings, "UPLOAD_TAG_GROUPS", {"拓也": "拓也,AI拓也"}
                ),
                mock.patch.object(settings, "UPLOAD_TAG_GROUP", "拓也"),
                mock.patch.object(settings, "UPLOAD_TAGS", ""),
                mock.patch.object(settings, "UPLOAD_USE_INFO_TAGS", False),
                mock.patch.object(
                    upload, "cookie_doc", return_value={"cookie_info": {}}
                ),
                mock.patch.object(
                    upload, "_find_upload_video", return_value=work / "v.mp4"
                ),
                mock.patch.object(upload, "BiliBili", self._FakeBili),
            ):
                upload.upload(work, **kw)
            return self._FakeBili.last.tag
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_default_group(self):
        self.assertEqual(self._run(), "拓也,AI拓也")

    def test_handwritten_tags_win(self):
        self.assertEqual(self._run(tags="手写1 手写2"), "手写1,手写2")

    def test_explicit_group(self):
        self.assertEqual(self._run(tag_group="拓也"), "拓也,AI拓也")


class PickVideoTest(unittest.TestCase):
    """投稿对象可选:默认仍是纯打码版 > 原视频(逐项与旧行为等价),烧录/切片/打码+烧录版
    只在显式指定时才投。"""

    def _work(self, names: list[str]):
        from pathlib import Path

        work = Path(harness.scratch(prefix="uppick-"))
        for n in names:
            (work / n).write_bytes(b"x")
        return work

    def _run(self, names: list[str], fn):
        import shutil

        work = self._work(names)
        try:
            return fn(work)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_default_prefers_masked(self):
        got = self._run(
            ["a.mp4", "a.masked.mp4", "a.burned.mp4"], upload._find_upload_video
        )
        self.assertEqual(got.name, "a.masked.mp4")

    def test_masked_burned_never_becomes_default(self):
        """打码+烧录版参与默认选中会静默改投稿对象 —— 它必须等用户显式选。"""
        got = self._run(
            ["a.mp4", "a.masked.mp4", "a.masked.burned.mp4"], upload._find_upload_video
        )
        self.assertEqual(got.name, "a.masked.mp4")

    def test_masked_cut_not_labelled_as_masked(self):
        """`a.masked.cut.mp4` 不是打码版:后缀按 PRODUCT_SUFFIXES 逐个剥,不认子串。"""
        rows = self._run(["a.mp4", "a.masked.cut.mp4"], upload.list_videos)
        self.assertEqual(rows[0]["name"], "a.mp4", "切片版抢了默认位")
        self.assertEqual(rows[1]["label"], "打码+切片版")

    def test_masked2_is_not_a_product(self):
        rows = self._run(["a.mp4", "a.masked2.mp4"], upload.list_videos)
        self.assertEqual(rows[0]["label"], "原视频")
        self.assertEqual(rows[1]["label"], "原视频", "a.masked2 被误判成派生产物")

    def test_default_ignores_burned_when_masked_absent(self):
        got = self._run(["a.mp4", "a.burned.mp4"], upload._find_upload_video)
        self.assertEqual(got.name, "a.mp4", "没有打码版时不该擅自投烧录版")

    def test_default_keeps_same_name_preference(self):
        """原视频回退沿用 WorkDir.video():优先与目录同名,再按扩展名顺序。"""
        import shutil
        from pathlib import Path

        root = Path(harness.scratch(prefix="uppick-"))
        work = root / "b"
        work.mkdir()
        (work / "b.mp4").write_bytes(b"x")
        (work / "aaa.mp4").write_bytes(b"x")
        try:
            self.assertEqual(upload._find_upload_video(work).name, "b.mp4")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_list_videos_order_and_labels(self):
        rows = self._run(
            ["a.mp4", "a.masked.mp4", "a.burned.mp4", "a.masked.burned.mp4", "x.txt"],
            upload.list_videos,
        )
        self.assertEqual(
            [r["name"] for r in rows],
            # 前三名是默认序(打码版 → 原视频);其余产物同 rank,仅按文件名展示排序
            ["a.masked.mp4", "a.mp4", "a.burned.mp4", "a.masked.burned.mp4"],
            rows,
        )
        self.assertEqual(
            [r["label"] for r in rows],
            ["打码版", "原视频", "烧录版", "打码+烧录版"],
        )
        self.assertNotIn("x.txt", [r["name"] for r in rows], "非视频文件不该入选")

    def test_explicit_name_wins(self):
        def check(work):
            for want in ("a.burned.mp4", "a.masked.burned.mp4", "a.mp4"):
                self.assertEqual(upload._find_upload_video(work, want).name, want)

        self._run(
            ["a.mp4", "a.masked.mp4", "a.burned.mp4", "a.masked.burned.mp4"], check
        )

    def test_rejects_path_and_unknown_name(self):
        def check(work):
            for bad in ("../a.mp4", "a.mp4/../a.mp4", "nope.mp4"):
                with self.assertRaises(SystemExit, msg=bad):
                    upload._find_upload_video(work, bad)

        self._run(["a.mp4"], check)

    def test_only_products_asks_for_explicit_pick(self):
        """只剩烧录/切片版时不替用户选,报错并列出可选(页面靠空默认项强制选)。"""

        def check(work):
            with self.assertRaises(SystemExit) as cm:
                upload._find_upload_video(work)
            self.assertIn("--video", str(cm.exception))
            self.assertIn("a.burned.mp4", str(cm.exception))

        self._run(["a.burned.mp4", "a.cut.mp4"], check)

    def test_empty_dir_raises(self):
        def check(work):
            self.assertEqual(upload.list_videos(work), [])
            with self.assertRaises(SystemExit):
                upload._find_upload_video(work)

        self._run([], check)


if __name__ == "__main__":
    unittest.main(verbosity=2)
