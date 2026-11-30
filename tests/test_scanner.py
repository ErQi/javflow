"""本地扫描与文件盘点的测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from javflow.scanner import (
    FAILED_DIRNAME,
    STAGE_DIRNAME,
    human_size,
    parse_nfo_actresses,
    scan_input,
    scan_library,
)

NFO_TEMPLATE = """<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
<movie>
  <title>{title}</title>
{actors}
</movie>
"""


def write_nfo(path: Path, title: str, actresses: list[str]) -> None:
    actors = "\n".join(f"  <actor>\n    <name>{name}</name>\n  </actor>" for name in actresses)
    path.write_text(NFO_TEMPLATE.format(title=title, actors=actors), encoding="utf-8")


def write_video(path: Path, size: int = 32) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * size)


class ScanInputTest(unittest.TestCase):
    def test_rules_follow_javsp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "待处理"
            write_video(root / "ABC-123.mp4", 64)
            write_video(root / "sub" / "DEF-456.mkv", 64)
            write_video(root / "小文件.mp4", 4)
            write_video(root / "skipdir" / "跳过.mp4", 64)
            write_video(root / ".hidden" / "隐藏.mp4", 64)
            write_video(root / STAGE_DIRNAME / "隔离.mp4", 64)
            write_video(root / FAILED_DIRNAME / "失败.mp4", 64)
            write_video(root / "nfodir" / "已整理.mp4", 64)
            (root / "nfodir" / "movie.nfo").write_text("<movie/>", encoding="utf-8")

            result = scan_input(
                root,
                extensions=(".mp4", ".mkv"),
                minimum_size=16,
                ignored_patterns=(r"^\.", r"^skipdir$"),
                skip_nfo_dir=True,
            )

        names = sorted(item.path.name for item in result.files)
        self.assertEqual(names, ["ABC-123.mp4", "DEF-456.mkv"])
        self.assertEqual(result.skipped_small, 1)
        self.assertEqual(result.skipped_nfo_dirs, 1)
        self.assertGreater(result.total_size, 0)


class NfoTest(unittest.TestCase):
    def test_parse_actress_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            nfo = Path(tmp) / "movie.nfo"
            write_nfo(nfo, "ABP-123", ["八掛うみ", " 三上悠亜 ", "八掛うみ"])
            self.assertEqual(parse_nfo_actresses(nfo), ["八掛うみ", "三上悠亜"])


class LibraryTest(unittest.TestCase):
    def test_counts_and_missing_nfo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "小电影"
            first = root / "八掛うみ" / "[ABP-123] 标题"
            write_video(first / "ABP-123.mp4")
            write_nfo(first / "movie.nfo", "ABP-123", ["八掛うみ", "共演者"])

            second = root / "三上悠亜" / "[ABP-456] 标题"
            write_video(second / "ABP-456.mp4")
            write_nfo(second / "movie.nfo", "ABP-456", ["共演者"])

            write_video(root / "新演员" / "[ABP-789] 标题" / "ABP-789.mp4")

            stats = scan_library(root)

        self.assertEqual(stats.films, 2)
        self.assertEqual(stats.actresses, {"八掛うみ": 1, "共演者": 2})
        self.assertEqual(stats.actress_count, 2)
        self.assertEqual(stats.missing_nfo_dirs, 1)
        self.assertEqual(len(stats.missing_nfo_samples), 1)

    def test_bad_nfo_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "小电影"
            bad = root / "坏文件"
            bad.mkdir(parents=True)
            (bad / "movie.nfo").write_text("<movie>", encoding="utf-8")
            write_video(bad / "坏文件.mp4")
            stats = scan_library(root)
        self.assertEqual(stats.bad_nfo, 1)
        self.assertEqual(stats.films, 0)

    def test_nfo_without_video_is_orphan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "小电影"
            orphan = root / "#未知女优" / "[ABC-001] 已删除影片"
            orphan.mkdir(parents=True)
            write_nfo(orphan / "movie.nfo", "ABC-001", ["已删演员"])
            stats = scan_library(root)
        self.assertEqual(stats.films, 0)
        self.assertEqual(stats.orphan_nfo_dirs, 1)
        self.assertEqual(stats.actress_count, 0)


class HumanSizeTest(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(human_size(512), "512B")
        self.assertEqual(human_size(1536), "1.5KB")
        self.assertEqual(human_size(2 * 1024**3), "2.0GB")


if __name__ == "__main__":
    unittest.main()
