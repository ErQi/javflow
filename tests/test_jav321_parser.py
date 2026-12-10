"""JAV321 解析测试（结构取自真实页面，内容为构造数据）。"""

from __future__ import annotations

import unittest

from javflow.scrapers.jav321 import parse_detail

HTML = """
<html><head><title>示例 abp-123</title></head><body>
<h3>日本語タイトル <small>abp-123 演员甲</small></h3>
<div class="panel-body">
  <img class="img-responsive" src="https://pics.dmm.co.jp/digital/video/118abp00123/118abp00123ps.jpg">
  <p>出演者</p><p>:</p>
  <p><a href="/star/1023513/1">演员甲</a></p>
  <p>メーカー</p><p>:</p><p>示例片商</p>
  <p>ジャンル</p><p>:</p>
  <p><a href="/genre/1036/1">巨乳</a></p>
  <p><a href="/genre/2001/1">単体作品</a></p>
  <p>品番</p><p>: abp-123</p>
  <p>配信開始日</p><p>: 2020-01-02</p>
  <p>収録時間</p><p>: 120 minutes</p>
  <p>シリーズ</p><p>:</p><p>示例系列</p>
  <p>これは作品の説明です。あらすじがここに入ります。長い文章が続きます。テスト用の文章です。</p>
</div>
<div class="navbar"><a href="/genre_list">ジャンル</a><a href="/series_title_list/1">シリーズ</a></div>
</body></html>
"""


class Jav321ParseTest(unittest.TestCase):
    def test_parse_detail(self) -> None:
        movie = parse_detail(HTML, "https://www.jav321.com/video/118abp00123")
        self.assertEqual(movie.title, "日本語タイトル")
        self.assertEqual(movie.num, "ABP-123")
        self.assertEqual(movie.actresses, ["演员甲"])
        self.assertEqual(movie.genres, ["巨乳", "単体作品"])
        self.assertEqual(movie.maker, "示例片商")
        self.assertEqual(movie.series, "示例系列")
        self.assertEqual(movie.release_date, "2020-01-02")
        self.assertEqual(movie.duration, 120)
        self.assertIn("作品の説明", movie.plot)
        self.assertTrue(movie.cover_url.endswith("118abp00123pl.jpg"))

    def test_missing_title(self) -> None:
        self.assertIsNone(parse_detail("<html><body>no title</body></html>"))


if __name__ == "__main__":
    unittest.main()
