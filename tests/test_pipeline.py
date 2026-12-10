"""流水线阶段测试（不联网）。"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from javflow.pipeline import run_pipeline
from support import make_settings, quiet_logger


class FilesStageTest(unittest.TestCase):
    def test_files_stage_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            settings = replace(
                settings,
                steps=("files",),
                dry_run=True,
                scraper=replace(settings.scraper, min_size_bytes=1024 * 1024),
            )
            (settings.input_dir / "ABC-123.mp4").write_bytes(b"0" * (2 * 1024 * 1024))
            film = settings.library_dir / "演员" / "[ABC-100] 标题"
            film.mkdir(parents=True)
            (film / "ABC-100.mp4").write_bytes(b"0" * 16)
            (film / "movie.nfo").write_text(
                "<movie><actor><name>演员</name></actor></movie>", encoding="utf-8"
            )

            with contextlib.redirect_stdout(io.StringIO()):
                result = run_pipeline(settings, quiet_logger("files"))

        metrics = result.stages[0].metrics
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(metrics["input_files"], 1)
        self.assertEqual(metrics["library_films"], 1)
        self.assertEqual(metrics["actresses"], 1)


class ScrapeDryRunTest(unittest.TestCase):
    def test_dry_run_identifies_without_moving(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            settings = replace(
                settings,
                steps=("scrape",),
                dry_run=True,
                scraper=replace(settings.scraper, min_size_bytes=1024 * 1024),
            )
            video = settings.input_dir / "ABC-123.mp4"
            video.write_bytes(b"0" * (2 * 1024 * 1024))

            with contextlib.redirect_stdout(io.StringIO()):
                result = run_pipeline(settings, quiet_logger("scrape"))

            self.assertTrue(video.exists())
            self.assertEqual(result.stages[0].status, "skip")
            self.assertIn("识别到 1/1", result.stages[0].message)


if __name__ == "__main__":
    unittest.main()
