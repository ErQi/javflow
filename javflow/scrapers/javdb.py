"""JavDB 解析：番号搜索 + 详情页字段。"""

from __future__ import annotations

import logging
import re
import time

from ..http import HttpClient
from ..models import Movie, VideoId
from ._html import attr, strip_tags

BASE = "https://javdb.com"
logger = logging.getLogger("javflow.scraper.javdb")

_LABELS = {
    "番號": "num", "番号": "num",
    "日期": "date",
    "時長": "duration", "时长": "duration",
    "片商": "maker",
    "發行": "publisher", "发行": "publisher",
    "系列": "series",
    "評分": "rating", "评分": "rating",
    "類別": "genres", "类别": "genres",
    "演員": "actresses", "演员": "actresses",
}

_SKIP_ACTORS = {"censored", "uncensored", "western", "fc2", "anime"}


def _panel_chunks(html: str) -> list[str]:
    starts = [match.start() for match in re.finditer(r'<div class="panel-block', html)]
    chunks: list[str] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else min(len(html), start + 4000)
        chunks.append(html[start:end])
    return chunks


def _detail_fields(html: str) -> dict[str, tuple[str, str]]:
    """返回 字段名 → (标签后的 HTML, 去掉标签的文本)。"""
    fields: dict[str, tuple[str, str]] = {}
    for chunk in _panel_chunks(html):
        label_match = re.search(r"<strong>(.*?)</strong>", chunk, re.S)
        if not label_match:
            continue
        label = re.sub(r"[:：]", "", strip_tags(label_match.group(1))).strip()
        key = _LABELS.get(label)
        if not key:
            continue
        value_html = chunk[label_match.end():]
        fields[key] = (value_html, strip_tags(value_html))
    return fields


def _clean_value(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    first = lines[0]
    return re.sub(r"^[^:：]{0,8}[:：]\s*", "", first).strip()


def parse_detail(html: str, url: str = "") -> Movie | None:
    num_match = re.search(r"<title>\s*(.*?)\s*\|", html, re.S)
    title_tag = num_match.group(1).strip() if num_match else ""

    current = re.search(r'<strong[^>]*class="current-title"[^>]*>(.*?)</strong>', html, re.S)
    original = re.search(r'<span[^>]*class="origin-title"[^>]*>(.*?)</span>', html, re.S)
    title = strip_tags(current.group(1)).strip() if current else ""
    original_title = strip_tags(original.group(1)).strip() if original else ""
    if not title and title_tag:
        title = re.sub(r"^[A-Za-z0-9_\-\s]{4,12}\s+", "", title_tag).strip()

    cover = ""
    for tag in re.findall(r"<img[^>]*>", html):
        if "video-cover" in tag:
            cover = attr(tag, "src") or attr(tag, "data-src")
            if cover:
                break

    fields = _detail_fields(html)
    movie = Movie(num="", title=title, original_title=original_title, cover_url=cover)
    if url:
        movie.sources["javdb"] = url

    num_text = strip_tags(fields.get("num", ("", ""))[0])
    num_hit = re.search(r"[A-Za-z]{2,6}\s*-\s*\d{2,5}|FC2-\d{5,8}", num_text)
    if num_hit:
        movie.num = re.sub(r"\s+", "", num_hit.group(0)).upper()

    date_hit = re.search(r"\d{4}-\d{2}-\d{2}", strip_tags(fields.get("date", ("", ""))[0]))
    if date_hit:
        movie.release_date = date_hit.group(0)

    duration_text = strip_tags(fields.get("duration", ("", ""))[0])
    duration_hit = re.search(r"(\d+)\s*分", duration_text)
    if duration_hit:
        movie.duration = int(duration_hit.group(1))

    movie.maker = _clean_value(fields.get("maker", ("", ""))[1])
    movie.series = _clean_value(fields.get("series", ("", ""))[1])

    rating_hit = re.search(r"([\d.]+)\s*分", strip_tags(fields.get("rating", ("", ""))[0]))
    if rating_hit:
        try:
            movie.rating = float(rating_hit.group(1))
        except ValueError:
            pass

    actors_chunk = fields.get("actresses", ("", ""))[0]
    for href, name in re.findall(r'href="/actors/([^"]+)"[^>]*>(.*?)</a>', actors_chunk, re.S):
        if href.strip("/").lower() in _SKIP_ACTORS:
            continue
        clean = strip_tags(name).strip()
        if clean and clean not in movie.actresses:
            movie.actresses.append(clean)

    for name in re.findall(r'href="/tags[^"]*"[^>]*>(.*?)</a>', fields.get("genres", ("", ""))[0], re.S):
        clean = strip_tags(name).strip()
        if clean and clean not in movie.genres:
            movie.genres.append(clean)

    return movie


class JavDbScraper:
    name = "javdb"

    def fetch(self, client: HttpClient, video: VideoId) -> Movie | None:
        search = None
        for attempt in (1, 2):
            search = client.get(f"{BASE}/search", params={"q": video.num, "f": "all"})
            if not _login_wall(search.text):
                break
            if attempt == 1:
                logger.warning("JavDB 触发风控要求登录，20 秒后重试：%s", video.num)
                time.sleep(20)
        if search is None or _login_wall(search.text):
            return None
        detail_url = _find_detail_url(search.text, video.num)
        if not detail_url:
            return None
        detail = client.get(detail_url)
        movie = parse_detail(detail.text, detail_url)
        if movie and not movie.num:
            movie.num = video.num
        return movie


def _login_wall(html: str) -> bool:
    """JavDB 请求过频时会返回登录页而不是搜索结果。"""
    if 'class="box"' in html:
        return False
    return "登入" in html[:4000] or "/login" in html[:4000]


def _find_detail_url(html: str, num: str) -> str | None:
    target = num.upper()
    for href, block in re.findall(r'<a href="(/v/[^"]+)"[^>]*class="box"[^>]*>(.*?)</a>', html, re.S):
        strong = re.search(r"<strong>(.*?)</strong>", block, re.S)
        if not strong:
            continue
        found = strip_tags(strong.group(1)).strip().upper()
        if found == target:
            return BASE + href
    return None
