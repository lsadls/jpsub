"""smoke:投稿路径使用本地 jpsub.bili,不再依赖 biliup Python 包。

阻断 biliup 模块后导入 jpsub.upload —— 若仍引用 biliup 则本测试失败。
同时断言裁剪保留项存在、裁剪项已移除(与 tests/verify_bili_vendor.py 的
AST 对拍互补:这里验运行时导入面,那里验源码等价性)。

运行:python -m unittest tests.verify_upload_local
"""

from __future__ import annotations

import sys
import unittest

_SAVED = {k: sys.modules.get(k) for k in ("biliup", "biliup.plugins", "biliup.plugins.bili_webup")}
sys.modules["biliup"] = None  # type: ignore[assignment]

from jpsub import bili, upload  # noqa: E402


class UploadLocalTest(unittest.TestCase):
    def test_uses_local_bili(self):
        self.assertIs(upload.BiliBili, bili.BiliBili, "upload 未使用本地 BiliBili")
        self.assertIs(upload.Data, bili.Data, "upload 未使用本地 Data")
        self.assertFalse(hasattr(upload, "_require_biliup"), "_require_biliup 未移除")

    def test_retained_methods(self):
        for name in ("upload_file", "upos", "_upload", "cover_up", "submit", "login_by_cookies"):
            self.assertTrue(hasattr(bili.BiliBili, name), f"BiliBili 缺少保留方法 {name}")
        for name in ("set_tag", "append", "delay_time"):
            self.assertTrue(hasattr(bili.Data, name), f"Data 缺少保留方法 {name}")

    def test_trimmed_methods_removed(self):
        for name in ("login_by_password", "submit_client", "cos", "kodo", "list_seasons"):
            self.assertFalse(hasattr(bili.BiliBili, name), f"裁剪项 {name} 仍存在")


class UploadPrefixTest(unittest.TestCase):
    """标题前缀必须落到 .env(页面标着「保存后长期有效」),只改运行时变量会重启即丢。"""

    def test_save_prefix_persists(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from jpsub import settings

        tmp = Path(tempfile.mkdtemp(prefix="uprefix-"))
        env = tmp / ".env"
        env.write_text('UPLOAD_PREFIX = ""  # 投稿标题前缀\nOTHER = "keep"\n', encoding="utf-8")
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
    """简介 = 标题/原作者/时间/URL + 原简介 + 末尾一行「标签: ...」;
    标签字段(投稿 tag)仍单独取自 info 标签行。"""

    def _work(self, tags_line: str) -> "object":
        import tempfile
        from pathlib import Path

        work = Path(tempfile.mkdtemp(prefix="upmeta-"))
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

    def test_desc_ends_with_tags_line(self):
        import shutil

        work = self._work("标签:测试,搬运\n")
        try:
            meta = upload.build_meta(work)
            self.assertTrue(
                meta["desc"].endswith("\n\n标签: 测试,搬运"), meta["desc"]
            )
            self.assertIn("原标题:测试标题", meta["desc"])
            self.assertIn("简介第一行\n原简介第二行", meta["desc"])
            self.assertEqual(meta["tags"], "测试, 搬运", "投稿 tag 字段被简介污染")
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
