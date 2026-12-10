"""JAV321 解析：番号搜索与作品简介。"""

from __future__ import annotations

import logging
import re

from ..http import HttpClient
from ..models import Movie, VideoId
from ._html import strip_tags

BASE = "https://www.jav321.com"
logger = logging.getLogger("javflow.scraper.jav321")

_LABEL_ALIASES = {
    "出演者": "actress",
    "メーカー": "maker",
    "ジャンル": "genre",
    "品番": "num",
    "配信開始日": "date",
    "収録時間": "duration",
    "シリーズ": "series",
}


def _text_lines(html: str) -> list[str]:
    return [line.strip() for line in strip_tags(html).splitlines() if line.strip()]


_KNOWN_LABELS = {"出演者", "メーカー", "ジャンル", "品番", "配信開始日", "収録時間", "シリーズ"}


def _field_value(lines: list[str], label: str) -> str:
    # 导航栏里也有“シリーズ/ジャンル”字样，详情字段在页面靠后，优先取最后一处
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        if line.rstrip(":：") != label and not line.startswith(label):
            continue
        rest = line[len(label):].lstrip(":： ").strip() if line.startswith(label) else ""
        if rest:
            return rest
        cursor = index + 1
        while cursor < len(lines) and lines[cursor].strip() in {":", "：", ""}:
            cursor += 1
        if cursor < len(lines):
            value = lines[cursor].strip()
            if value not in _KNOWN_LABELS:
                return value
    return ""


_SYNOPSIS_BLOCK = re.compile(
    r'<div class="row"><div class="col-md-12">(.*?)</div></div>', re.S
)
_JUNK_HINTS = ("bittorrent", "download", "dmm", "出演者", "品番", "メーカー", "配信開始日")


def _synopsis(html: str) -> str:
    """作品简介：取播放器下方 ``div.row > div.col-md-12`` 的纯文本段落。

    页面里同结构的块还有缩略图推荐位（内部是标签）和空块，
    以及「标题 + 演员 + bittorrent Download dmm」的页头，都要跳过。
    """
    for match in _SYNOPSIS_BLOCK.finditer(html):
        inner = match.group(1).strip()
        if not inner or "<" in inner:
            continue
        text = re.sub(r"\s+", " ", strip_tags(inner)).strip()
        if len(text) < 40 or not re.search(r"[。！？!?]", text):
            continue
        lowered = text.lower()
        if any(hint in lowered for hint in _JUNK_HINTS):
            continue
        return text
    return _synopsis_from_paragraphs(html)


def _synopsis_from_paragraphs(html: str) -> str:
    """兜底：老结构里 ``panel-body`` 下的长段落。"""
    candidates = []
    for match in re.finditer(r"<p[^>]*>(.*?)</p>", html, re.S):
        text = re.sub(r"\s+", " ", strip_tags(match.group(1))).strip()
        if len(text) >= 40 and re.search(r"[。！？!?]", text) and "http" not in text:
            if not any(hint in text.lower() for hint in _JUNK_HINTS):
                candidates.append(text)
    return candidates[0] if candidates else ""


def parse_detail(html: str, url: str = "") -> Movie | None:
    title_match = re.search(r"<h3[^>]*>(.*?)</h3>", html, re.S)
    if not title_match:
        return None
    title_html = re.sub(r"<small[\s\S]*?</small>", "", title_match.group(1))
    title = strip_tags(title_html).splitlines()[0].strip() if strip_tags(title_html) else ""
    if not title:
        return None

    cover_base = ""
    cover_match = re.search(
        r'src="(https?://pics\.dmm\.co\.jp/digital/video/[^"]+?)(?:ps|pl)\.jpg', html
    )
    if cover_match:
        cover_base = cover_match.group(1)
    cover_url = f"{cover_base}pl.jpg" if cover_base else ""

    lines = _text_lines(html)
    movie = Movie(
        num="",
        title=title,
        original_title=title,
        cover_url=cover_url,
        fanart_url=cover_url,
        plot=_synopsis(html),
        maker=_field_value(lines, "メーカー"),
        series=_field_value(lines, "シリーズ"),
    )
    if url:
        movie.sources["jav321"] = url

    for name in _unique(re.findall(r'href="/star/\d+/1"[^>]*>(.*?)</a>', html, re.S)):
        if name.strip():
            movie.actresses.append(name.strip())
    for name in _unique(re.findall(r'href="/genre/\d+/1"[^>]*>(.*?)</a>', html, re.S)):
        if name.strip():
            movie.genres.append(name.strip())

    date_hit = re.search(r"\d{4}-\d{2}-\d{2}", _field_value(lines, "配信開始日"))
    if date_hit:
        movie.release_date = date_hit.group(0)
    duration_hit = re.search(r"(\d+)", _field_value(lines, "収録時間"))
    if duration_hit:
        movie.duration = int(duration_hit.group(1))

    num_hit = re.search(r"[A-Za-z]{2,6}-\d{2,5}|FC2-\d{5,8}", _field_value(lines, "品番"))
    if num_hit:
        movie.num = num_hit.group(0).upper()
    return movie


def _unique(values: list[str]) -> list[str]:
    result: list[str] = []
    for raw in values:
        name = strip_tags(raw).strip()
        if name and name not in result:
            result.append(name)
    return result


class Jav321Scraper:
    name = "jav321"

    def fetch(self, client: HttpClient, video: VideoId) -> Movie | None:
        response = client.post(f"{BASE}/search", {"sn": video.num})
        if "/video/" not in response.url:
            return None
        movie = parse_detail(response.text, response.url)
        if movie:
            movie.num = movie.num or video.num
        return movie
