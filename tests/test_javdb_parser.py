"""JavDB 解析测试（结构取自真实页面，内容为构造数据）。"""

from __future__ import annotations

import unittest

from javflow.scrapers.javdb import _find_detail_url, parse_detail

SEARCH_HTML = """
<div class="movie-list">
  <a href="/v/AAAAA" class="box" title="Sample">
    <div class="video-title"><strong>ABC-123</strong> 示例标题</div>
  </a>
  <a href="/v/BBBBB" class="box" title="Other">
    <div class="video-title"><strong>XYZ-999</strong> 其它</div>
  </a>
</div>
"""

DETAIL_HTML = """
<html><head><title>ABC-123 示例标题 | JavDB</title></head><body>
<h2 class="title is-4">
  <strong>ABC-123 </strong>
  <strong class="current-title">中文标题</strong>
  <span style="display: none" class="origin-title">日本語のタイトル</span>
</h2>
<img class="video-cover" width="600" height="404" data-movie-detail-target="cover"
     src="https://c0.jdbstatic.com/covers/ab/ABCDE.jpg" />
<div class="panel-block first-block">
  <strong>番號:</strong> &nbsp;<span class="value"><a href="/video_codes/ABC">ABC</a>-123</span>
</div>
<div class="panel-block">
  <strong>日期:</strong> &nbsp;<span class="value">2020-01-02</span>
</div>
<div class="panel-block">
  <strong>時長:</strong> &nbsp;<span class="value">120 分鍾</span>
</div>
<div class="panel-block">
  <strong>片商:</strong> &nbsp;<span class="value"><a href="/makers/1">示例片商</a></span>
</div>
<div class="panel-block">
  <strong>系列:</strong> &nbsp;<span class="value"><a href="/series/1">示例系列</a></span>
</div>
<div class="panel-block">
  <strong>評分:</strong> &nbsp;<span class="value"><span class="score-stars"></span>4.25分, 由10人評價</span>
</div>
<div class="panel-block">
  <strong>類別:</strong> &nbsp;<span class="value"><a href="/tags?c1=1">巨乳</a> ,&nbsp;<a href="/tags?c1=2">單體作品</a></span>
</div>
<div class="panel-block">
  <strong>演員:</strong> &nbsp;<a href="/actors/abc">演员甲</a>
  <a href="/actors/censored">有碼</a>
</div>
</body></html>
"""


class JavDbParseTest(unittest.TestCase):
    def test_find_detail_url(self) -> None:
        self.assertEqual(_find_detail_url(SEARCH_HTML, "ABC-123"), "https://javdb.com/v/AAAAA")
        self.assertIsNone(_find_detail_url(SEARCH_HTML, "NOPE-1"))

    def test_parse_detail(self) -> None:
        movie = parse_detail(DETAIL_HTML, "https://javdb.com/v/AAAAA")
        self.assertEqual(movie.num, "ABC-123")
        self.assertEqual(movie.title, "中文标题")
        self.assertEqual(movie.original_title, "日本語のタイトル")
        self.assertEqual(movie.cover_url, "https://c0.jdbstatic.com/covers/ab/ABCDE.jpg")
        self.assertEqual(movie.release_date, "2020-01-02")
        self.assertEqual(movie.duration, 120)
        self.assertEqual(movie.maker, "示例片商")
        self.assertEqual(movie.series, "示例系列")
        self.assertAlmostEqual(movie.rating, 4.25)
        self.assertEqual(movie.actresses, ["演员甲"])
        self.assertEqual(movie.genres, ["巨乳", "單體作品"])


if __name__ == "__main__":
    unittest.main()
