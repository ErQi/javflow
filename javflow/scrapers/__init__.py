"""影片信息刮削：按站点拆分解析器，结果按字段补齐合并。"""

from __future__ import annotations

import logging
from typing import Protocol

from ..http import HttpClient
from ..models import Movie, VideoId

logger = logging.getLogger("javflow.scraper")


class Scraper(Protocol):
    name: str

    def fetch(self, client: HttpClient, video: VideoId) -> Movie | None: ...


def merge_movies(movies: list[Movie]) -> Movie | None:
    """合并多个站点的结果：先出现的值优先，缺失字段由后续站点补齐。"""
    available = [movie for movie in movies if movie is not None]
    if not available:
        return None
    merged = available[0]
    for movie in available[1:]:
        merged.merge(movie)
    return merged


def scrape(
    client: HttpClient,
    video: VideoId,
    scrapers: list[Scraper],
    *,
    required: tuple[str, ...] = ("title", "cover_url"),
) -> Movie | None:
    """依次尝试各站点并合并结果（后面的站点补齐缺失字段）。"""
    results: list[Movie] = []
    for scraper in scrapers:
        try:
            movie = scraper.fetch(client, video)
        except Exception as exc:  # noqa: BLE001 - 单站失败不影响其它站点
            logger.warning("%s 抓取失败：%s", scraper.name, exc)
            continue
        if movie is None:
            logger.info("%s 未收录 %s", scraper.name, video.num)
            continue
        results.append(movie)
    merged = merge_movies(results)
    if merged is None:
        return None
    missing = [field for field in required if not getattr(merged, field)]
    if missing:
        logger.warning("%s 缺少必需字段：%s", video.num, "、".join(missing))
        return None
    return merged
