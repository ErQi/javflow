"""FANZA（DMM）解析与“同番号多作品”选择测试。"""

from __future__ import annotations

import datetime
import unittest

from javflow.models import VideoId
from javflow.scrapers.fanza import FanzaScraper, parse_detail, to_cid

HTML = """
<html><head><title>タイトル｜FANZA動画</title></head><body>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product",
"name":"テスト用タイトル","description":"これは作品の説明です。長い文章が続きます。",
"image":["https://pics.dmm.co.jp/digital/video/abc00123/abc00123ps.jpg",
"https://pics.dmm.co.jp/digital/video/abc00123/abc00123pl.jpg"],
"sku":"abc00123","brand":{"@type":"Brand","name":"テスト片商"},
"subjectOf":{"@type":"VideoObject","uploadDate":"2022-04-21",
"actor":[{"@type":"Person","name":"女優A"},{"@type":"Person","name":"女優B"}]},
"aggregateRating":{"@type":"AggregateRating","ratingValue":4.2,"ratingCount":5}}</script>
</body></html>
"""

OLD = HTML.replace("テスト用タイトル", "古い作品").replace("2022-04-21", "2020-01-01").replace(
    "女優A", "女優X").replace("女優B", "女優Y")
NEW = HTML.replace("テスト用タイトル", "新しい作品").replace("2022-04-21", "2025-01-01").replace(
    "女優A", "女優A").replace("女優B", "女優B")


class FakeClient:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.urls: list[str] = []

    def get(self, url, *, params=None, headers=None):
        self.urls.append(url)
        for key, html in self.pages.items():
            if key in url:
                return _Response(html)
        raise RuntimeError("404")


class _Response:
    def __init__(self, text: str) -> None:
        self.text = text


class FanzaParseTest(unittest.TestCase):
    def test_to_cid(self) -> None:
        self.assertEqual(to_cid("HMN-808"), "hmn00808")
        self.assertEqual(to_cid("SSIS-046"), "ssis00046")
        self.assertEqual(to_cid("ABP-950"), "abp00950")
        self.assertIsNone(to_cid("FC2-1234567"))

    def test_parse_detail(self) -> None:
        movie = parse_detail(HTML, "https://www.dmm.co.jp/digital/videoa/-/detail/=/cid=abc00123/")
        self.assertEqual(movie.title, "テスト用タイトル")
        self.assertIn("作品の説明", movie.plot)
        self.assertEqual(movie.maker, "テスト片商")
        self.assertAlmostEqual(movie.rating, 4.2)
        self.assertEqual(movie.release_date, "2022-04-21")
        self.assertEqual(movie.actresses, ["女優A", "女優B"])
        self.assertTrue(movie.cover_url.endswith("abc00123pl.jpg"))

    def test_missing_ldjson(self) -> None:
        self.assertIsNone(parse_detail("<html><body>no data</body></html>"))

    def test_pick_by_closest_date(self) -> None:
        # 同番号两个作品：旧作 2020-01-01、新作 2025-01-01；影片 2022 年加入 → 选旧作
        client = FakeClient({"cid=mikr00018": NEW, "cid=1mikr00018": OLD})
        added = datetime.datetime(2022, 6, 1).timestamp()
        movie = FanzaScraper().fetch(client, VideoId(num="MIKR-018", added_at=added))
        self.assertEqual(movie.title, "古い作品")
        self.assertEqual(movie.sources["fanza_cid"], "1mikr00018")

    def test_pick_newest_when_added_near_new(self) -> None:
        client = FakeClient({"cid=mikr00018": NEW, "cid=1mikr00018": OLD})
        added = datetime.datetime(2025, 7, 23).timestamp()
        movie = FanzaScraper().fetch(client, VideoId(num="MIKR-018", added_at=added))
        self.assertEqual(movie.title, "新しい作品")

    def test_fallback_to_newest(self) -> None:
        client = FakeClient({"cid=mikr00018": NEW, "cid=1mikr00018": OLD})
        movie = FanzaScraper().fetch(client, VideoId(num="MIKR-018"))
        self.assertEqual(movie.title, "新しい作品")


if __name__ == "__main__":
    unittest.main()
