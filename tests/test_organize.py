"""归档、命名与图片裁剪测试。"""

from __future__ import annotations

import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from javflow.models import Movie
from javflow.organize import (
    format_fields,
    move_video,
    safe_component,
    save_images,
    target_dir,
    unique_path,
    write_nfo,
)


def jpeg_bytes(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), (128, 64, 32))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


class NameTest(unittest.TestCase):
    def test_safe_component(self) -> None:
        self.assertEqual(safe_component('a/b:c*d?"e'), "a_b_c_d__e")
        self.assertEqual(safe_component("  标题...  "), "标题")
        self.assertEqual(safe_component("", 10), "未知")
        self.assertLessEqual(len(safe_component("长" * 200, 20)), 20)

    def test_target_dir(self) -> None:
        movie = Movie(num="ABC-123", title="标题", actresses=["演员甲", "演员乙"])
        with tempfile.TemporaryDirectory() as tmp:
            dest = target_dir(movie, Path(tmp), "{actress}\\[{num}] {title}")
        self.assertEqual(dest.name, "[ABC-123] 标题")
        self.assertEqual(dest.parent.name, "演员甲,演员乙")

    def test_format_fields_defaults(self) -> None:
        fields = format_fields(Movie(num="X-1"))
        self.assertEqual(fields["actress"], "未知演员")


class NfoTest(unittest.TestCase):
    def test_write_nfo(self) -> None:
        movie = Movie(
            num="ABC-123",
            title="中文标题",
            original_title="日本語",
            plot="简介",
            actresses=["演员甲"],
            genres=["巨乳"],
            release_date="2020-01-02",
            duration=120,
            maker="片商",
            series="系列",
            rating=4.2,
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "movie.nfo"
            write_nfo(movie, path)
            root = ET.parse(path).getroot()
        self.assertEqual(root.findtext("title"), "ABC-123 中文标题")
        self.assertEqual(root.findtext("originaltitle"), "日本語")
        self.assertEqual(root.findtext("plot"), "简介")
        self.assertEqual(root.findtext("runtime"), "120")
        self.assertEqual([node.text for node in root.findall("genre")], ["巨乳"])
        self.assertEqual(root.findtext("uniqueid"), "ABC-123")
        self.assertEqual(root.findtext("studio"), "片商")
        self.assertEqual(root.findtext("set/name"), "系列")
        self.assertEqual(root.findtext("actor/name"), "演员甲")


class ImagesTest(unittest.TestCase):
    def test_poster_is_two_by_three(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fanart, poster = save_images(jpeg_bytes(800, 539), Path(tmp))
            with Image.open(fanart) as fanart_img:
                fanart_size = fanart_img.size
            with Image.open(poster) as poster_img:
                poster_size = poster_img.size
        self.assertEqual(fanart_size, (800, 539))
        ratio = poster_size[0] / poster_size[1]
        self.assertAlmostEqual(ratio, 2 / 3, places=2)


class MoveTest(unittest.TestCase):
    def test_move_and_unique(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "a.mp4"
            source.write_bytes(b"x")
            dest_dir = root / "lib"
            first = move_video(source, dest_dir, "ABC-123")
            self.assertEqual(first.name, "ABC-123.mp4")
            self.assertFalse(source.exists())

            second_source = root / "b.mp4"
            second_source.write_bytes(b"y")
            second = move_video(second_source, dest_dir, "ABC-123")
            self.assertNotEqual(first, second)
            self.assertIn("(1)", second.name)


if __name__ == "__main__":
    unittest.main()
