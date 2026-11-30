"""汇总输出与结果文件的测试。"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from javflow.pipeline import run_pipeline
from support import make_settings, quiet_logger, write_nfo, write_video


class ReportTest(unittest.TestCase):
    def test_writes_summary_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("files",), dry_run=True)
            write_video(settings.javsp.input_dir / "ABC-123.mp4")
            film_dir = settings.javsp.library_dir / "演员"
            write_nfo(film_dir / "movie.nfo", ["演员"])
            write_video(film_dir / "ABC-100.mp4")

            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                result = run_pipeline(settings, quiet_logger("report"))

            run_dir = Path(buffer.getvalue().split("结果目录：")[1].splitlines()[0].strip())
            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            files_payload = json.loads((run_dir / "files.json").read_text(encoding="utf-8"))

        self.assertEqual(result.status, "ok")
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["stages"][0]["name"], "files")
        self.assertEqual(files_payload["library_films"], 1)
        self.assertIn("汇总", buffer.getvalue())
        self.assertIn("待整理 1 个", buffer.getvalue())

    def test_partial_status_when_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False)
            write_video(settings.javsp.input_dir / "ABC-123.mp4")
            # 上游不存在 → 启动失败，阶段标记为 fail
            with contextlib.redirect_stdout(io.StringIO()):
                result = run_pipeline(settings, quiet_logger("report-fail"))
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.exit_code, 1)


if __name__ == "__main__":
    unittest.main()
