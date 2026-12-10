"""FANZA（DMM）解析测试。"""

from __future__ import annotations

import unittest

from javflow.scrapers.fanza import parse_detail, to_cid

HTML = """
<html><head><title>タイトル｜FANZA動画</title></head><body>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product",
"name":"テスト用タイトル","description":"これは作品の説明です。長い文章が続きます。",
"image":["https://pics.dmm.co.jp/digital/video/abc00123/abc00123ps.jpg",
"https://pics.dmm.co.jp/digital/video/abc00123/abc00123pl.jpg"],
"sku":"abc00123","brand":{"@type":"Brand","name":"テスト片商"},
"aggregateRating":{"@type":"AggregateRating","ratingValue":4.2,"ratingCount":5}}</script>
</body></html>
"""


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
        self.assertTrue(movie.cover_url.endswith("abc00123pl.jpg"))

    def test_missing_ldjson(self) -> None:
        self.assertIsNone(parse_detail("<html><body>no data</body></html>"))


if __name__ == "__main__":
    unittest.main()
