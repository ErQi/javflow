"""媒体库整理（tidy）测试。"""

from __future__ import annotations

import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from javflow.tidy import apply_plan, base_num, build_plan, orphan_dirs, scan_films


class FakeTranslator:
    def translate(self, text: str) -> str:
        return f"译:{text}"


def write_nfo(folder: Path, *, title: str, plot: str = "", actors: list[str] | None = None,
              num: str = "", dateadded: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    root = ET.Element("movie")
    ET.SubElement(root, "title").text = title
    if plot:
        ET.SubElement(root, "plot").text = plot
    if num:
        ET.SubElement(root, "uniqueid", type="num", default="true").text = num
    if dateadded:
        ET.SubElement(root, "dateadded").text = dateadded
    for name in actors or []:
        actor = ET.SubElement(root, "actor")
        ET.SubElement(actor, "name").text = name
    ET.ElementTree(root).write(folder / "movie.nfo", encoding="utf-8", xml_declaration=True)


class BaseNumTest(unittest.TestCase):
    def test_strips_subtitle_suffix(self) -> None:
        self.assertEqual(base_num("STARS-525-C"), "STARS-525")
        self.assertEqual(base_num("stars-525 ch"), "STARS-525")
        self.assertEqual(base_num("HUNTB-735-C"), "HUNTB-735")
        self.assertEqual(base_num("SSIS-1c"), "SSIS-1")

    def test_keeps_plain_number(self) -> None:
        self.assertEqual(base_num("ABP-123"), "ABP-123")
        self.assertEqual(base_num("FC2-1321072"), "FC2-1321072")
        self.assertEqual(base_num("HUNTC-001"), "HUNTC-001")


class ScanTest(unittest.TestCase):
    def test_scan_films_and_orphans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "库"
            film = library / "演员A" / "[ABC-123-C] 标题"
            write_nfo(film, title="ABC-123 标题", actors=["演员A"], num="ABC-123")
            (film / "ABC-123.mp4").write_bytes(b"x" * 10)
            orphan = library / "旧演员" / "[ABC-123-C] 旧标题"
            write_nfo(orphan, title="旧", actors=["旧演员"], num="ABC-123")

            films = scan_films(library)
            orphans = orphan_dirs(library, films)

        self.assertEqual(len(films), 1)
        self.assertEqual(films[0].num, "ABC-123")
        self.assertEqual(films[0].code, "ABC-123")
        self.assertEqual(orphans, [orphan])


class PlanTest(unittest.TestCase):
    def test_plan_uses_canonical_actress_and_translates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "库"
            folder = library / "中文名" / "[ABC-123-C] 中文标题"
            write_nfo(folder, title="ABC-123 中文标题", plot="", actors=["中文名"], num="ABC-123")
            (folder / "ABC-123.mp4").write_bytes(b"x")

            films = scan_films(library)
            casts = {"ABC-123": {"num": "ABC-123", "found": True,
                                 "actresses": ["かな"], "title": "日本語タイトル",
                                 "plot": "日本語の説明"}}
            plan = build_plan(library, films, casts, FakeTranslator())

            item = plan.films[0]
            self.assertEqual(item.actresses, ["かな"])
            self.assertTrue(item.target is not None)
            self.assertEqual(item.target.parent.name, "かな")
            self.assertEqual(item.target.name, "[ABC-123] 中文标题")
            # 简介由 polish/fanza 负责，tidy 不再从抓取缓存补简介
            self.assertEqual(item.plot, "")
            self.assertIn("演员规范化", item.reasons)
            self.assertNotIn("补简介", item.reasons)

    def test_plan_keeps_folder_when_already_canonical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "库"
            folder = library / "演员A" / "[ABC-123] 标题"
            folder.mkdir(parents=True)
            video = folder / "ABC-123.mp4"
            video.write_bytes(b"x")
            added = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(video.stat().st_ctime))
            write_nfo(folder, title="ABC-123 标题", plot="简介", actors=["演员A"], num="ABC-123",
                      dateadded=added)

            films = scan_films(library)
            casts = {"ABC-123": {"num": "ABC-123", "found": True, "actresses": ["演员A"],
                                 "title": "标题", "plot": ""}}
            plan = build_plan(library, films, casts, FakeTranslator())

        self.assertIsNone(plan.films[0].target)
        self.assertFalse(plan.films[0].write_nfo)

    def test_duplicate_keeps_largest_video(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "库"
            small = library / "演员A" / "[ABC-123] 标题"
            write_nfo(small, title="ABC-123 标题", plot="p", actors=["演员A"], num="ABC-123")
            (small / "ABC-123.mp4").write_bytes(b"x" * 5)
            large = library / "演员B" / "[ABC-123] 标题"
            write_nfo(large, title="ABC-123 标题", plot="p", actors=["演员B"], num="ABC-123")
            (large / "ABC-123.mp4").write_bytes(b"x" * 50)

            films = scan_films(library)
            plan = build_plan(library, films, {}, FakeTranslator())

        self.assertEqual(len(plan.duplicates), 1)
        drop, keep = plan.duplicates[0]
        self.assertEqual(drop.folder, small)
        self.assertEqual(keep.folder, large)


class ApplyTest(unittest.TestCase):
    def test_apply_moves_rewrites_and_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "库"
            folder = library / "中文名" / "[ABC-123-C] 中文标题"
            write_nfo(folder, title="ABC-123 中文标题", plot="", actors=["中文名"], num="ABC-123")
            (folder / "ABC-123.mp4").write_bytes(b"x")
            orphan = library / "旧" / "[ABC-123] 旧"
            write_nfo(orphan, title="旧", actors=["旧"], num="ABC-123")

            films = scan_films(library)
            orphans = orphan_dirs(library, films)
            casts = {"ABC-123": {"num": "ABC-123", "found": True, "actresses": ["かな"],
                                 "title": "日本語", "plot": "日本語の説明"}}
            plan = build_plan(library, films, casts, FakeTranslator())
            report = apply_plan(plan, library, backup_root=root / "logs",
                                archive_root=root / "备份")

            target = library / "かな" / "[ABC-123] 中文标题"
            self.assertTrue((target / "ABC-123.mp4").is_file())
            node = ET.parse(target / "movie.nfo").getroot()
            title = node.findtext("title")
            artists = [a.findtext("name") for a in node.findall("actor")]
            backups = list((root / "logs").rglob("movie.nfo"))
            archived = list((root / "备份").rglob("movie.nfo"))

        self.assertEqual(report.renamed, 1)
        self.assertEqual(report.nfo_written, 1)
        self.assertEqual(report.archived_orphans, 1)
        self.assertEqual(title, "ABC-123 中文标题")
        self.assertEqual(artists, ["かな"])
        self.assertEqual(len(backups), 1)
        self.assertEqual(len(archived), 1)

    def test_orphan_with_same_name_as_target_is_archived_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "库"
            film = library / "中文名" / "[ABC-123-C] 日文标题"
            write_nfo(film, title="ABC-123 中文标题", plot="p", actors=["中文名"], num="ABC-123")
            (film / "ABC-123.mp4").write_bytes(b"x")
            # 上一次改名残留：目录名与本次目标完全相同，但没有视频
            stale = library / "中文名" / "[ABC-123] 中文标题"
            write_nfo(stale, title="ABC-123 中文标题", plot="p", actors=["中文名"], num="ABC-123")

            films = scan_films(library)
            plan = build_plan(library, films, {}, FakeTranslator())
            report = apply_plan(plan, library, backup_root=root / "logs",
                                archive_root=root / "备份")
            target = library / "中文名" / "[ABC-123] 中文标题"
            videos = list(library.rglob("*.mp4"))
            archived = list((root / "备份").rglob("*.nfo"))
            moved_in_place = (target / "ABC-123.mp4").is_file()

        self.assertEqual(report.archived_orphans, 1)
        self.assertEqual(len(videos), 1)
        self.assertTrue(str(videos[0]).startswith(str(library)))
        self.assertEqual(len(archived), 1)
        self.assertTrue(moved_in_place, msg=f"target={target} videos={videos}")

    def test_apply_archives_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "库"
            small = library / "演员A" / "[ABC-123] 标题"
            write_nfo(small, title="ABC-123 标题", plot="p", actors=["演员A"], num="ABC-123")
            (small / "ABC-123.mp4").write_bytes(b"x" * 5)
            large = library / "演员B" / "[ABC-123] 标题"
            write_nfo(large, title="ABC-123 标题", plot="p", actors=["演员B"], num="ABC-123")
            (large / "ABC-123.mp4").write_bytes(b"x" * 50)

            films = scan_films(library)
            plan = build_plan(library, films, {}, FakeTranslator())
            report = apply_plan(plan, library, backup_root=root / "logs",
                                archive_root=root / "备份")
            remaining = [p for p in library.rglob("*.mp4")]

        self.assertEqual(report.archived_duplicates, 1)
        self.assertEqual(len(remaining), 1)
        self.assertIn("演员B", str(remaining[0]))

    def test_render_keeps_unknown_fields_and_sets_dateadded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "库"
            folder = library / "演员A" / "[ABC-123] 标题"
            folder.mkdir(parents=True)
            (folder / "ABC-123.mp4").write_bytes(b"x")
            (folder / "movie.nfo").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<movie>\n"
                "  <title>ABC-123 标题</title>\n"
                "  <country>日本</country>\n"
                "  <tag>打码情况未知</tag>\n"
                "  <uniqueid type=\"num\" default=\"true\">ABC-123</uniqueid>\n"
                "</movie>\n",
                encoding="utf-8",
            )

            films = scan_films(library)
            plan = build_plan(library, films, {}, FakeTranslator())
            report = apply_plan(plan, library, backup_root=Path(tmp) / "logs",
                                archive_root=Path(tmp) / "备份")
            node = ET.parse(folder / "movie.nfo").getroot()
            country = node.findtext("country")
            tag = node.findtext("tag")
            dateadded = node.findtext("dateadded")

        self.assertEqual(report.nfo_written, 1)
        self.assertEqual(country, "日本")
        self.assertEqual(tag, "打码情况未知")
        self.assertTrue(dateadded)


if __name__ == "__main__":
    unittest.main()
