"""控制台进度测试。"""

from __future__ import annotations

import io
import unittest

from javflow.progress import LiveStatus, display_width, truncate_display


class DisplayWidthTest(unittest.TestCase):
    def test_width_and_truncate(self) -> None:
        self.assertEqual(display_width("ab"), 2)
        self.assertEqual(display_width("演员"), 4)
        text = truncate_display("正在下载一位很长的演员名字abcdef", 12)
        self.assertLessEqual(display_width(text), 12)
        self.assertTrue(text.endswith("…"))


class LiveStatusTest(unittest.TestCase):
    def test_non_tty_output(self) -> None:
        stream = io.StringIO()
        status = LiveStatus("刮削", stream=stream)
        status.update("ABC-123（1/2）")
        status.close()
        output = stream.getvalue()
        self.assertIn("刮削", output)
        self.assertIn("ABC-123", output)

    def test_silent_run(self) -> None:
        stream = io.StringIO()
        status = LiveStatus("静默", stream=stream)
        status.close()
        self.assertIn("等待上游输出", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
