"""流水线编排的测试（files / refresh 阶段）。"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from javflow.emby import Library, Person
from javflow.pipeline import run_pipeline
from support import make_settings, quiet_logger, write_nfo, write_video


class StubEmbyClient:
    """替代真实 Emby 的假客户端，记录调用顺序。"""

    calls: list[str] = []
    uploads: list[tuple[str, bytes]] = []
    persons_result: list[Person] = [
        Person(id="1", name="八掛うみ", has_image=True),
        Person(id="2", name="三上悠亜", has_image=False),
    ]

    def __init__(self, host: str, api_key: str, *, timeout: float = 20.0) -> None:
        StubEmbyClient.calls.append("init")

    def find_library(self, target: Path) -> Library:
        StubEmbyClient.calls.append("find_library")
        return Library(id="493", name="小电影", paths=(str(target),))

    def wait_refresh(self, *, timeout: int, grace: int, poll: float = 2.0) -> str:
        StubEmbyClient.calls.append("wait_refresh")
        return "completed"

    def persons(self, library_id: str | None = None) -> list[Person]:
        StubEmbyClient.calls.append("persons")
        return list(StubEmbyClient.persons_result)

    def upload_person_image(self, person_id: str, image: bytes) -> None:
        StubEmbyClient.calls.append("upload")
        StubEmbyClient.uploads.append((person_id, image))


class FilesStageTest(unittest.TestCase):
    def test_files_stage_reports_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root)
            write_video(settings.javsp.input_dir / "ABC-123.mp4")
            film_dir = settings.javsp.library_dir / "演员" / "[ABC-100] 标题"
            write_nfo(film_dir / "movie.nfo", ["演员"])
            write_video(film_dir / "ABC-100.mp4")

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


class AvatarsStageTest(unittest.TestCase):
    def setUp(self) -> None:
        self._original = list(StubEmbyClient.persons_result)

    def tearDown(self) -> None:
        StubEmbyClient.persons_result = self._original

    def test_inventory_uses_local_sources(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("avatars",), dry_run=True)
            film_dir = settings.javsp.library_dir / "演员A"
            write_nfo(film_dir / "movie.nfo", ["八掛うみ"])
            write_video(film_dir / "ABC-001.mp4")
            (root / "Avatar").mkdir()
            (root / "image").mkdir()
            (root / "Getter").mkdir()
            (root / "Getter" / "Filetree.json").write_text(
                json.dumps({"Content": {"g": {"八掛うみ.jpg": "x.jpg?t=1"}}}, ensure_ascii=False),
                encoding="utf-8",
            )
            StubEmbyClient.persons_result = [
                Person(id="1", name="八掛うみ", has_image=False)
            ]
            StubEmbyClient.calls = []
            with mock.patch("javflow.pipeline.EmbyClient", StubEmbyClient):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-avatars"))

        self.assertEqual(result.exit_code, 0)
        metrics = result.stages[0].metrics
        self.assertEqual(metrics["actresses"], 1)
        self.assertEqual(metrics["actionable"], 1)
        self.assertEqual(metrics["repo_count"], 1)
        self.assertEqual(metrics["imported"], 0)

    def test_emby_unavailable_degrades_to_local(self) -> None:
        from javflow.emby import EmbyError

        class FailingClient(StubEmbyClient):
            def find_library(self, target: Path) -> Library:
                raise EmbyError("连不上")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("avatars",), dry_run=True)
            film_dir = settings.javsp.library_dir / "演员A"
            write_nfo(film_dir / "movie.nfo", ["演员A"])
            write_video(film_dir / "ABC-001.mp4")
            StubEmbyClient.calls = []
            with mock.patch("javflow.pipeline.EmbyClient", FailingClient):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-avatars-offline"))

        self.assertEqual(result.stages[0].status, "warn")
        self.assertEqual(result.stages[0].metrics["actresses"], 1)

    def test_emby_persons_failure_degrades_to_warn(self) -> None:
        from javflow.emby import EmbyError

        class FailingPersons(StubEmbyClient):
            def persons(self, library_id: str | None = None) -> list[Person]:
                raise EmbyError("/Persons 返回 500")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("avatars",), dry_run=True)
            film_dir = settings.javsp.library_dir / "演员A"
            write_nfo(film_dir / "movie.nfo", ["演员A"])
            write_video(film_dir / "ABC-001.mp4")
            StubEmbyClient.calls = []
            with mock.patch("javflow.pipeline.EmbyClient", FailingPersons):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-persons-fail"))

        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stages[0].status, "warn")
        self.assertFalse(result.stages[0].metrics["emby_available"])

    def test_local_cached_avatar_uploaded(self) -> None:
        from javflow.gfriends import GfriendsReport

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("avatars",), dry_run=False)
            film_dir = settings.javsp.library_dir / "演员A"
            write_nfo(film_dir / "movie.nfo", ["演员A"])
            write_video(film_dir / "ABC-001.mp4")
            (root / "image").mkdir()
            (root / "image" / "演员A.jpg").write_bytes(b"cached-jpeg")
            StubEmbyClient.persons_result = [Person(id="7", name="演员A", has_image=False)]
            StubEmbyClient.uploads = []
            StubEmbyClient.calls = []
            fake_report = GfriendsReport(executed=True, imported=0, duration=0.1)
            with mock.patch("javflow.pipeline.EmbyClient", StubEmbyClient), mock.patch(
                "javflow.pipeline.run_inputer", return_value=fake_report
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-avatars-upload"))

        self.assertEqual(result.stages[0].metrics["uploaded_local"], 1)
        self.assertEqual(StubEmbyClient.uploads, [("7", b"cached-jpeg")])


class RefreshStageTest(unittest.TestCase):
    def setUp(self) -> None:
        StubEmbyClient.calls = []

    def test_refresh_reports_persons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("refresh",), dry_run=False)
            with mock.patch("javflow.pipeline.EmbyClient", StubEmbyClient):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-refresh"))

        self.assertEqual(result.exit_code, 0)
        metrics = result.stages[0].metrics
        self.assertEqual(metrics["persons"], 2)
        self.assertEqual(metrics["persons_with_image"], 1)
        self.assertEqual(metrics["scan"], "completed")
        self.assertIn("wait_refresh", StubEmbyClient.calls)

    def test_dry_run_skips_refresh_post(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("refresh",), dry_run=True)
            with mock.patch("javflow.pipeline.EmbyClient", StubEmbyClient):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-refresh-dry"))

        self.assertEqual(result.stages[0].metrics["scan"], "dry-run")
        self.assertNotIn("wait_refresh", StubEmbyClient.calls)

    def test_emby_failure_marks_stage_failed(self) -> None:
        class BrokenClient(StubEmbyClient):
            def find_library(self, target: Path) -> Library:
                from javflow.emby import EmbyError

                raise EmbyError("无法连接 Emby")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = make_settings(root, steps=("refresh",), dry_run=False)
            with mock.patch("javflow.pipeline.EmbyClient", BrokenClient):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_pipeline(settings, quiet_logger("pipeline-refresh-fail"))

        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stages[0].status, "fail")
        self.assertIn("无法连接 Emby", result.stages[0].message)


if __name__ == "__main__":
    unittest.main()
