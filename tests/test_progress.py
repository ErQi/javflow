"""实时进度输出与上游进度解析的测试。"""

from __future__ import annotations

import io
import unittest

from javflow import gfriends, javsp
from javflow.progress import LiveStatus, display_width, truncate_display


class DisplayWidthTest(unittest.TestCase):
    def test_cjk_counts_as_two(self) -> None:
        self.assertEqual(display_width("ab"), 2)
        self.assertEqual(display_width("演员"), 4)

    def test_truncate_keeps_limit(self) -> None:
        text = truncate_display("正在导入一位很长的演员名字abcdef", 12)
        self.assertLessEqual(display_width(text), 12)
        self.assertTrue(text.endswith("…"))


class LiveStatusTest(unittest.TestCase):
    def test_non_tty_prints_updates_and_closes(self) -> None:
        stream = io.StringIO()
        status = LiveStatus("测试进度", stream=stream)
        status.update("正在导入：演员A")
        status.close()
        output = stream.getvalue()
        self.assertIn("测试进度", output)
        self.assertIn("正在导入：演员A", output)
        self.assertTrue(output.endswith("\n"))

    def test_silent_run_still_reports_elapsed(self) -> None:
        stream = io.StringIO()
        status = LiveStatus("静默", stream=stream)
        # 不调用 update，仅构造与关闭也应留下“等待上游输出”的一行
        status.close()
        self.assertIn("等待上游输出", stream.getvalue())


class ProgressParseTest(unittest.TestCase):
    def test_javsp_tqdm_percent(self) -> None:
        self.assertEqual(javsp.progress_text("整理影片:  62%|####| 5/8 [00:08]"), "整理影片 62%")
        self.assertEqual(javsp.progress_text("步骤:  25%|##"), "步骤 25%")
        self.assertEqual(
            javsp.progress_text("正在整理: ABP-123.mp4"), "整理：ABP-123.mp4"
        )
        self.assertEqual(javsp.progress_text("未找到影片文件"), "未识别到可整理的影片")
        self.assertIsNone(javsp.progress_text("无关输出"))

    def test_gfriends_active_and_stage(self) -> None:
        self.assertEqual(
            gfriends.progress_text("正在导入：八掛うみ"), "正在导入：八掛うみ"
        )
        self.assertEqual(gfriends.progress_text(">> 下载头像..."), "下载头像…")
        self.assertEqual(gfriends.progress_text("√ 导入完成"), "导入完成")
        self.assertIsNone(gfriends.progress_text("无关输出"))


if __name__ == "__main__":
    unittest.main()
