"""FANZA（DMM）解析：作品简介与日文标题。

DMM 现在把详情页重定向到 ``video.dmm.co.jp`` 的 SPA，普通 UA 只能拿到空壳；
用 Googlebot UA 时会返回服务端渲染的完整页面，里面带 JSON-LD（name/description/brand/rating）。
"""

from __future__ import annotations

import json
import logging
import re

from ..http import HttpClient
from ..models import Movie, VideoId
from ._html import strip_tags

BASE = "https://www.dmm.co.jp"
logger = logging.getLogger("javflow.scraper.fanza")

#: 服务端渲染只对爬虫 UA 开放；age_check_done 用来跳过 R18 认证页
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Accept-Language": "ja,en-US;q=0.9",
    "Cookie": "age_check_done=1",
}


def to_cid(num: str) -> str | None:
    """``HMN-808`` → ``hmn00808``（DMM 的 cid：小写前缀 + 5 位数字）。"""
    match = re.match(r"^([A-Za-z]+)-(\d+)$", (num or "").strip())
    if not match:
        return None
    return f"{match.group(1).lower()}{int(match.group(2)):05d}"


def parse_detail(html: str, url: str = "") -> Movie | None:
    match = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    name = (payload.get("name") or "").strip()
    description = (payload.get("description") or "").strip()
    if not name and not description:
        return None
    images = payload.get("image") or []
    if isinstance(images, str):
        images = [images]
    cover = next((item for item in images if "pl.jpg" in item), images[0] if images else "")
    brand = payload.get("brand") or {}
    movie = Movie(
        num="",
        title=name,
        original_title=name,
        plot=description,
        cover_url=cover,
        maker=brand.get("name", "") if isinstance(brand, dict) else "",
    )
    rating = payload.get("aggregateRating") or {}
    try:
        movie.rating = float(rating.get("ratingValue") or 0)
    except (TypeError, ValueError):
        pass
    if url:
        movie.sources["fanza"] = url
    return movie


class FanzaScraper:
    name = "fanza"

    def fetch(self, client: HttpClient, video: VideoId) -> Movie | None:
        cid = to_cid(video.num)
        if not cid:
            return None
        url = f"{BASE}/digital/videoa/-/detail/=/cid={cid}/"
        response = client.get(url, headers=HEADERS)
        movie = parse_detail(response.text, url)
        if movie is None:
            return None
        movie.num = video.num
        return movie
