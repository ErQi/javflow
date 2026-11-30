"""流水线编排的测试（files 阶段）。"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from javflow.pipeline import run_pipeline
from support import make_settings, quiet_logger, write_nfo, write_video


class FilesStageTest(unittest.TestCase):
    def test_files_stage_reports_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            write_video(settings.javsp.input_dir / "ABC-123.mp4")
            write_nfo(
                settings.javsp.library_dir / "演员" / "[ABC-100] 标题" / "movie.nfo", ["演员"]
            )

            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                result = run_pipeline(settings, quiet_logger("pipeline"))

        self.assertEqual(result.exit_code, 0)
        self.assertEqual([stage.name for stage in result.stages], ["files"])
        metrics = result.stages[0].metrics
        self.assertEqual(metrics["input_files"], 1)
        self.assertEqual(metrics["library_films"], 1)
        self.assertEqual(metrics["actresses"], 1)
        self.assertIn("待整理 1 个", buffer.getvalue())

    def test_unknown_stage_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",))
            with contextlib.redirect_stdout(io.StringIO()):
                result = run_pipeline(settings, quiet_logger("pipeline-skip"))
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stages[0].status, "skip")


if __name__ == "__main__":
    unittest.main()
