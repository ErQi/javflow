"""JavSP 集成的测试：配置改写、批量执行、失败隔离与隔离目录恢复。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from javflow.config import render_javsp_config
from javflow.javsp import recover_stage, scrape
from javflow.runner import RunResult
from javflow.scanner import FAILED_DIRNAME, STAGE_DIRNAME
from support import make_settings, quiet_logger, write_video

RAW_CONFIG = """\
scanner:
  input_directory:  G:\\旧目录
  ignored_folder_name_pattern: ['^\\.', '^#recycle$']
  manual: yes
summarizer:
  move_files: true
other:
  interactive: true
  check_update: true
  auto_update: true
"""


class RenderConfigTest(unittest.TestCase):
    def test_flags_and_ignored_dirs(self) -> None:
        text = render_javsp_config(
            RAW_CONFIG, input_dir=Path(r"G:\新目录"), extra_ignored=(STAGE_DIRNAME, FAILED_DIRNAME)
        )
        self.assertIn(r"input_directory:  G:\新目录", text)
        self.assertIn("manual: false", text)
        self.assertIn("interactive: false", text)
        self.assertIn("check_update: false", text)
        self.assertIn("auto_update: false", text)
        self.assertIn("^_javflow_stage$", text)
        self.assertIn("#整理失败", text)
        self.assertIn("^#recycle$", text)


def _input_dir_from_config(argv: list[str]) -> Path:
    config_path = Path(argv[argv.index("-c") + 1])
    for line in config_path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("input_directory:"):
            return Path(line.split(":", 1)[1].strip())
    raise AssertionError("生成的配置里没有 input_directory")


def make_runner(library: Path, moves_per_call: list[set[str] | None], code: int = 0, output: str = ""):
    """构造假 runner：每次调用按 moves_per_call 决定移动哪些文件。"""
    calls: list[list[str]] = []

    def runner(argv, *, cwd, timeout, log, on_segment=None):
        calls.append(list(argv))
        index = len(calls) - 1
        allowed = moves_per_call[index] if index < len(moves_per_call) else moves_per_call[-1]
        target = _input_dir_from_config(argv)
        for path in sorted(target.rglob("*.mp4")):
            if allowed is not None and path.name not in allowed:
                continue
            dest = library / "演员" / f"[{path.stem}] 标题" / path.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(dest))
        return RunResult(code=code, output=output, timed_out=False, duration=0.01)

    return runner, calls


class ScrapeTest(unittest.TestCase):
    def test_batch_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False)
            write_video(settings.javsp.input_dir / "ABP-001.mp4")
            write_video(settings.javsp.input_dir / "ABP-002.mp4")
            runner, calls = make_runner(settings.javsp.library_dir, [None])

            report = scrape(settings, quiet_logger("scrape"), root / "run", runner=runner)

            self.assertEqual(report.pending, 2)
            self.assertEqual(report.processed, 2)
            self.assertEqual(report.failed, [])
            self.assertEqual(len(calls), 1)
            self.assertIn("-c", calls[0])
            self.assertTrue((settings.javsp.library_dir / "演员" / "[ABP-001] 标题" / "ABP-001.mp4").exists())

    def test_batch_failure_returns_to_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False)
            first = write_video(settings.javsp.input_dir / "ABP-001.mp4")
            second = write_video(settings.javsp.input_dir / "ABP-002.mp4")
            runner, calls = make_runner(
                settings.javsp.library_dir, [{"ABP-001.mp4"}, None], code=1, output="抓取失败"
            )

            report = scrape(settings, quiet_logger("scrape-fail"), root / "run", runner=runner)

            failed_dir = settings.javsp.input_dir / FAILED_DIRNAME
            self.assertEqual(report.pending, 2)
            self.assertEqual(report.processed, 2)
            self.assertEqual(report.failed, [])
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())
            self.assertFalse(failed_dir.exists())
            self.assertEqual(len(calls), 2)

    def test_isolation_failure_quarantines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False)
            write_video(settings.javsp.input_dir / "ABP-001.mp4")
            write_video(settings.javsp.input_dir / "ABP-002.mp4")
            runner, calls = make_runner(settings.javsp.library_dir, [set()], code=1, output="抓取失败")

            report = scrape(settings, quiet_logger("scrape-quarantine"), root / "run", runner=runner)

            failed_dir = settings.javsp.input_dir / FAILED_DIRNAME
            self.assertEqual(report.processed, 0)
            self.assertEqual(len(report.failed), 2)
            self.assertEqual(report.quarantined, 2)
            self.assertEqual(len(list(failed_dir.rglob("*.mp4"))), 2)
            # 批量 1 次 + 逐文件 2 次
            self.assertEqual(len(calls), 3)

    def test_unrecognized_hint_skips_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False)
            write_video(settings.javsp.input_dir / "random-video.mp4")
            runner, calls = make_runner(
                settings.javsp.library_dir, [set()], code=1, output="未找到影片文件"
            )

            report = scrape(settings, quiet_logger("scrape-noid"), root / "run", runner=runner)

            self.assertEqual(report.quarantined, 1)
            self.assertEqual(len(report.failed), 1)
            self.assertEqual(len(calls), 1)

    def test_empty_input_skips_without_running(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False)
            runner, calls = make_runner(settings.javsp.library_dir, [None])

            report = scrape(settings, quiet_logger("scrape-empty"), root / "run", runner=runner)

            self.assertEqual(report.pending, 0)
            self.assertIn("没有可整理", report.skipped)
            self.assertEqual(calls, [])

    def test_dry_run_does_not_execute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=True)
            write_video(settings.javsp.input_dir / "ABP-001.mp4")
            runner, calls = make_runner(settings.javsp.library_dir, [None])

            report = scrape(settings, quiet_logger("scrape-dry"), root / "run", runner=runner)

            self.assertTrue(report.skipped.startswith("dry-run"))
            self.assertEqual(calls, [])
            self.assertIsNone(report.config_path)

    def test_no_move_mode_reports_without_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=False, move_files=False)
            write_video(settings.javsp.input_dir / "ABP-001.mp4")
            runner, calls = make_runner(settings.javsp.library_dir, [set()])

            report = scrape(settings, quiet_logger("scrape-nomove"), root / "run", runner=runner)

            self.assertEqual(len(report.failed), 1)
            self.assertEqual(report.quarantined, 0)
            self.assertEqual(len(calls), 1)

    def test_recover_stage_moves_files_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",))
            staged = settings.javsp.input_dir / STAGE_DIRNAME / "子目录" / "ABP-001.mp4"
            write_video(staged)

            moved = recover_stage(settings.javsp.input_dir, quiet_logger("recover"))

            self.assertEqual(moved, 1)
            self.assertTrue((settings.javsp.input_dir / "子目录" / "ABP-001.mp4").exists())

    def test_dry_run_does_not_recover_staged_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("scrape",), dry_run=True)
            staged = settings.javsp.input_dir / STAGE_DIRNAME / "ABP-001.mp4"
            write_video(staged)
            write_video(settings.javsp.input_dir / "ABP-002.mp4")
            runner, calls = make_runner(settings.javsp.library_dir, [None])

            report = scrape(settings, quiet_logger("scrape-dry-stage"), root / "run", runner=runner)

            self.assertTrue(staged.exists())
            self.assertFalse((settings.javsp.input_dir / "ABP-001.mp4").exists())
            self.assertIn("未恢复", report.skipped)
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
