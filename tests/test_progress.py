"""控制台进度测试。"""

from __future__ import annotations

import io
import unittest

from javflow.progress import (
    LiveStatus,
    display_width,
    render_scrape_failure,
    render_scrape_item,
    truncate_display,
)
from javflow.models import Movie, VideoId
from pathlib import Path


class ScrapeRenderTest(unittest.TestCase):
    def test_render_item(self) -> None:
        item = type("Item", (), {})()
        item.video = VideoId(num="ABP-123")
        item.movie = Movie(
            num="ABP-123",
            title="中文标题",
            original_title="日本語タイトル",
            plot="这是一段简介。" * 10,
            actresses=["演员甲", "演员乙"],
            release_date="2024-01-02",
        )
        item.destination = Path(r"G:\电影\小电影\演员甲\[ABP-123] 中文标题")
        item.library = Path(r"G:\电影\小电影")
        item.cover_bytes = 1024 * 1024
        item.translated = ["标题", "简介"]
        item.elapsed = 12.3
        text = render_scrape_item(1, 2, item)
        self.assertIn("[1/2] ABP-123", text)
        self.assertIn("演员甲、演员乙", text)
        self.assertIn("标题  ABP-123 中文标题", text)
        self.assertIn("原名  日本語タイトル", text)
        self.assertIn("封面 1.0 MB", text)
        self.assertIn("翻译 标题+简介", text)
        self.assertIn(r"演员甲\[ABP-123] 中文标题", text)

    def test_render_failure(self) -> None:
        text = render_scrape_failure(2, 2, "XYZ-999", "所有站点均未获取到影片信息")
        self.assertEqual(text, "[2/2] XYZ-999\n    × 所有站点均未获取到影片信息")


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
