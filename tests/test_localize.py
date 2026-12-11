"""存量库汉化测试。"""

from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from javflow.localize import localize


class FakeTranslator:
    """把日文替换成可识别的中文。"""

    def translate(self, text: str, *, names=(), source: str = "") -> str:
        return text.replace("日本語", "中文").replace("テスト", "测试")


NFO_JA = """<?xml version="1.0" encoding="utf-8"?>
<movie>
  <title>ABC-123 日本語タイトル</title>
  <originaltitle>日本語タイトル</originaltitle>
  <plot>これはテストの説明です。</plot>
  <uniqueid type="num" default="true">ABC-123</uniqueid>
</movie>
"""

NFO_ZH = """<?xml version="1.0" encoding="utf-8"?>
<movie>
  <title>ABC-456 已经是中文标题</title>
  <plot>已经是中文简介。</plot>
</movie>
"""


class LocalizeTest(unittest.TestCase):
    def test_translate_title_and_plot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "小电影"
            film = library / "演员" / "[ABC-123] 标题" / "movie.nfo"
            film.parent.mkdir(parents=True)
            film.write_text(NFO_JA, encoding="utf-8")
            (film.parent / "ABC-123.mp4").write_bytes(b"x")

            report = localize(
                library,
                FakeTranslator(),
                __import__("logging").getLogger("test"),
                backup_root=root / "logs",
            )

            root_node = ET.parse(film).getroot()
            title = root_node.findtext("title")
            plot = root_node.findtext("plot")
            backups = list((root / "logs").rglob("movie.nfo"))

        self.assertEqual(report.scanned, 1)
        self.assertEqual(report.translated_titles, 1)
        self.assertEqual(report.translated_plots, 1)
        self.assertEqual(title, "ABC-123 中文タイトル")
        self.assertIn("测试", plot)
        self.assertEqual(len(backups), 1)

    def test_skips_chinese_and_orphans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "小电影"
            chinese = library / "演员" / "[ABC-456] 标题" / "movie.nfo"
            chinese.parent.mkdir(parents=True)
            chinese.write_text(NFO_ZH, encoding="utf-8")
            (chinese.parent / "ABC-456.mp4").write_bytes(b"x")

            orphan = library / "#未知" / "[OLD-1] 已删除" / "movie.nfo"
            orphan.parent.mkdir(parents=True)
            orphan.write_text(NFO_JA, encoding="utf-8")

            report = localize(
                library, FakeTranslator(), __import__("logging").getLogger("test"), backup_root=root / "logs"
            )

        self.assertEqual(report.scanned, 1)
        self.assertEqual(report.translated_titles, 0)
        self.assertEqual(report.skipped, 1)

    def test_dry_run_does_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "小电影"
            film = library / "演员" / "movie.nfo"
            film.parent.mkdir(parents=True)
            film.write_text(NFO_JA, encoding="utf-8")
            (film.parent / "ABC-123.mp4").write_bytes(b"x")
            before = film.read_text(encoding="utf-8")

            report = localize(
                library,
                FakeTranslator(),
                __import__("logging").getLogger("test"),
                backup_root=root / "logs",
                dry_run=True,
            )

            after = film.read_text(encoding="utf-8")

        self.assertEqual(report.translated_titles, 1)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
