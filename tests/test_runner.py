"""子进程 runner 的测试。"""

from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path

from javflow.runner import decode_bytes, run_command


def _logger() -> logging.Logger:
    logger = logging.getLogger("javflow.test.runner")
    logger.setLevel(logging.CRITICAL)
    logger.handlers = [logging.NullHandler()]
    return logger


class RunCommandTest(unittest.TestCase):
    def test_captures_output_and_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_command(
                [sys.executable, "-c", "print('你好 javflow')"],
                cwd=Path(tmp),
                timeout=30,
                log=_logger(),
                heartbeat=5,
            )
        self.assertEqual(result.code, 0)
        self.assertFalse(result.timed_out)
        self.assertIn("你好 javflow", result.output)

    def test_nonzero_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_command(
                [sys.executable, "-c", "import sys; print('失败'); sys.exit(3)"],
                cwd=Path(tmp),
                timeout=30,
                log=_logger(),
                heartbeat=5,
            )
        self.assertEqual(result.code, 3)
        self.assertIn("失败", result.output)

    def test_timeout_kills_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_command(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                cwd=Path(tmp),
                timeout=1,
                log=_logger(),
                heartbeat=0.2,
            )
        self.assertTrue(result.timed_out)
        self.assertLess(result.duration, 20)

    def test_missing_executable_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RuntimeError):
                run_command(
                    [str(Path(tmp) / "不存在的程序.exe")],
                    cwd=Path(tmp),
                    timeout=5,
                    log=_logger(),
                )


class DecodeTest(unittest.TestCase):
    def test_utf8(self) -> None:
        self.assertEqual(decode_bytes("演员".encode("utf-8")), "演员")

    def test_gbk_fallback(self) -> None:
        self.assertEqual(decode_bytes("演员".encode("gbk")), "演员")


if __name__ == "__main__":
    unittest.main()
