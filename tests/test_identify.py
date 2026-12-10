"""番号识别测试。"""

from __future__ import annotations

import unittest

from javflow.identify import identify


class IdentifyTest(unittest.TestCase):
    def test_common_names(self) -> None:
        cases = {
            "ABP-123.mp4": "ABP-123",
            "abp123.mkv": "ABP-123",
            "hhd800.com@ABP-123-C.mp4": "ABP-123",
            "[ThZu.Cc]SSIS-001ch.mp4": "SSIS-001",
            "SSIS-001uc.mkv": "SSIS-001",
            "FC2-1234567.mp4": "FC2-1234567",
            "fc2ppv-1234567.mp4": "FC2-1234567",
            "118abp00123.mp4": "ABP-123",
            "ABP-123-4K.mp4": "ABP-123",
            "HD-1080P-ABP-123.mp4": "ABP-123",
        }
        for filename, expected in cases.items():
            with self.subTest(filename=filename):
                video = identify(filename)
                self.assertIsNotNone(video)
                self.assertEqual(video.num, expected)

    def test_unrecognized(self) -> None:
        for filename in ("random-video.mp4", "1080p.mp4", "movie.mkv", "sample.ts"):
            with self.subTest(filename=filename):
                self.assertIsNone(identify(filename))

    def test_kind(self) -> None:
        self.assertEqual(identify("FC2-1234567.mp4").kind, "fc2")
        self.assertEqual(identify("118abp00123.mp4").kind, "cid")
        self.assertEqual(identify("ABP-123.mp4").kind, "dvd")


if __name__ == "__main__":
    unittest.main()
