"""流水线编排的测试（files 阶段）。"""

from __future__ import annotations

import contextlib
import io
import logging
import tempfile
import unittest
from pathlib import Path

from javflow.config import EmbySettings, GfriendsApp, JavSpApp, Settings
from javflow.pipeline import run_pipeline


def make_settings(root: Path, *, steps: tuple[str, ...] = ("files",), dry_run: bool = True) -> Settings:
    input_dir = root / "待处理"
    library_dir = root / "小电影"
    input_dir.mkdir(parents=True, exist_ok=True)
    library_dir.mkdir(parents=True, exist_ok=True)
    javsp = JavSpApp(
        exe=root / "JavSP.exe",
        workdir=root,
        config_path=root / "config.yml",
        timeout=60,
        move_files=True,
        input_dir=input_dir,
        library_dir=library_dir,
        minimum_size=1,
        extensions=(".mp4", ".mkv"),
        ignored_patterns=(),
        skip_nfo_dir=True,
        raw_config="",
    )
    gfriends = GfriendsApp(
        exe=root / "Gfriends Inputer.exe",
        home=root,
        config_path=root / "config.ini",
        timeout=60,
    )
    emby = EmbySettings(host="http://127.0.0.1:8096/", api_key="k", library_name="", refresh_timeout=5, refresh_grace=1)
    return Settings(
        base_dir=root,
        log_dir=root / "logs",
        steps=steps,
        dry_run=dry_run,
        javsp=javsp,
        gfriends=gfriends,
        emby=emby,
    )


def _logger() -> logging.Logger:
    logger = logging.getLogger("javflow.test.pipeline")
    logger.setLevel(logging.CRITICAL)
    logger.handlers = [logging.NullHandler()]
    return logger


class FilesStageTest(unittest.TestCase):
    def test_files_stage_reports_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            video = settings.javsp.input_dir / "ABC-123.mp4"
            video.write_bytes(b"0" * 32)
            film_dir = settings.javsp.library_dir / "演员" / "[ABC-100] 标题"
            film_dir.mkdir(parents=True)
            (film_dir / "movie.nfo").write_text(
                "<movie><actor><name>演员</name></actor></movie>", encoding="utf-8"
            )

            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                result = run_pipeline(settings, _logger())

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
                result = run_pipeline(settings, _logger())
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stages[0].status, "skip")


if __name__ == "__main__":
    unittest.main()
