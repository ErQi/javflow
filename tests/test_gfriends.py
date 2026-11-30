"""Gfriends 调用与结果解析的测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from javflow.gfriends import parse_summary, preflight, run_inputer
from javflow.runner import RunResult
from support import make_settings, quiet_logger

SAMPLE_OUTPUT = """
√ 导入完成
Emby / Jellyfin 演职人员共 1069 人，其中 800 人之前已有头像
本次导入/更新头像 12 枚，还有 269 人没有头像
"""


def prepare_home(root: Path, *, with_lib: bool = True) -> None:
    (root / "config.ini").write_text("[媒体服务器]\nHost_Url = http://x/\nHost_API = k\n", encoding="utf-8")
    if with_lib:
        lib = root / "Lib"
        lib.mkdir()
        (lib / "opencv_face_detector_uint8.pb").write_bytes(b"pb")
        (lib / "opencv_face_detector.pbtxt").write_bytes(b"txt")


class PreflightTest(unittest.TestCase):
    def test_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare_home(root)
            settings = make_settings(root)
            self.assertEqual(preflight(settings), "")

    def test_missing_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare_home(root)
            (root / "config.ini").unlink()
            settings = make_settings(root)
            self.assertIn("config.ini", preflight(settings))

    def test_missing_face_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare_home(root, with_lib=False)
            settings = make_settings(root)
            self.assertIn("opencv_face_detector", preflight(settings))


class ParseSummaryTest(unittest.TestCase):
    def test_parse(self) -> None:
        summary = parse_summary(SAMPLE_OUTPUT)
        self.assertEqual(summary["imported"], 12)
        self.assertEqual(summary["persons"], 1069)
        self.assertEqual(summary["before_with_image"], 800)

    def test_empty_output(self) -> None:
        self.assertEqual(parse_summary("没有需要下载的头像"), {})


class RunInputerTest(unittest.TestCase):
    def test_invocation_and_parse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare_home(root)
            settings = make_settings(root)
            calls: list[list[str]] = []

            def fake_runner(argv, *, cwd, timeout, log, on_segment=None):
                calls.append([str(item) for item in argv])
                self.assertEqual(Path(cwd), root)
                return RunResult(code=0, output=SAMPLE_OUTPUT, timed_out=False, duration=1.0)

            report = run_inputer(settings, quiet_logger("gfriends"), runner=fake_runner)

        self.assertTrue(report.executed)
        self.assertEqual(report.imported, 12)
        self.assertEqual(calls[0][1:], ["-q", "--skip-update"])

    def test_skip_when_preflight_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)  # 没有 config.ini / Lib

            def fake_runner(*args, **kwargs):  # pragma: no cover - 不应被调用
                raise AssertionError("preflight 失败时不应运行上游程序")

            report = run_inputer(settings, quiet_logger("gfriends-skip"), runner=fake_runner)

        self.assertFalse(report.executed)
        self.assertIn("config.ini", report.skipped)


if __name__ == "__main__":
    unittest.main()
