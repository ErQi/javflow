"""FANZA（DMM）解析：作品简介与日文标题。

DMM 现在把详情页重定向到 ``video.dmm.co.jp`` 的 SPA，普通 UA 只能拿到空壳；
用 Googlebot UA 时会返回服务端渲染的完整页面，里面带 JSON-LD（name/description/brand/rating）。
"""

from __future__ import annotations

import datetime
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
    subject = payload.get("subjectOf") or {}
    if isinstance(subject, dict):
        movie.release_date = str(subject.get("uploadDate") or "")[:10]
        for actor in subject.get("actor") or []:
            actor_name = actor.get("name") if isinstance(actor, dict) else str(actor)
            if actor_name and actor_name not in movie.actresses:
                movie.actresses.append(str(actor_name).strip())
    rating = payload.get("aggregateRating") or {}
    try:
        movie.rating = float(rating.get("ratingValue") or 0)
    except (TypeError, ValueError):
        pass
    if url:
        movie.sources["fanza"] = url
    if payload.get("sku"):
        movie.sources["fanza_cid"] = str(payload["sku"])
    return movie


def _build(cid: str, movie: Movie, video: VideoId) -> Movie:
    movie.num = video.num
    movie.sources["fanza_cid"] = cid
    return movie


class FanzaScraper:
    name = "fanza"

    def fetch(self, client: HttpClient, video: VideoId) -> Movie | None:
        base = to_cid(video.num)
        if not base:
            return None
        # 同一番号在 DMM 可能对应多个作品（例如 mikr00018 与 1mikr00018），
        # 先都取一遍，再用演员名对齐；对不上时取发行时间最新的那个。
        candidates: list[tuple[str, Movie]] = []
        for cid in (base, "1" + base):
            url = f"{BASE}/digital/videoa/-/detail/=/cid={cid}/"
            try:
                response = client.get(url, headers=HEADERS)
            except Exception:  # noqa: BLE001 - 某个 cid 不存在就跳过
                continue
            movie = parse_detail(response.text, url)
            if movie is not None:
                candidates.append((cid, _build(cid, movie, video)))
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0][1]
        # 同番号多个作品：优先取“发行日期离影片加入时间最近”的那个（用户默认口径），
        # 没有加入时间时取发行时间最新的。
        if video.added_at:
            target = datetime.date.fromtimestamp(video.added_at)
            dated = []
            for _, movie in candidates:
                try:
                    released = datetime.date.fromisoformat(movie.release_date)
                except (TypeError, ValueError):
                    continue
                dated.append((abs((released - target).days), movie))
            if dated:
                return min(dated, key=lambda item: item[0])[1]
        return max((movie for _, movie in candidates), key=lambda movie: movie.release_date or "")


def _norm(name: str) -> str:
    return re.sub(r"[\s　]+", "", (name or "")).lower()
