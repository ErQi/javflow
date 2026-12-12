"""用真实抓取结果预览控制台输出（不移动文件）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.config import load_settings
from javflow.http import HttpClient
from javflow.models import VideoId
from javflow.progress import render_scrape_failure, render_scrape_item
from javflow.scrapers import scrape
from javflow.scrapers.fanza import FanzaScraper
from javflow.scrapers.jav321 import Jav321Scraper
from javflow.scrapers.javdb import JavDbScraper
from javflow.translate import Translator, needs_translation

settings = load_settings()
client = HttpClient(proxy=settings.network.proxy, timeout=settings.network.timeout,
                   retries=settings.network.retries, interval=2.0)
translator = Translator(client, engine="google")
scrapers = [JavDbScraper(), Jav321Scraper(), FanzaScraper()]

for index, num in enumerate(("PPPE-456", "ABP-950"), start=1):
    video = VideoId(num=num)
    movie = scrape(client, video, scrapers)
    if movie is None:
        print(render_scrape_failure(index, 2, num, "所有站点均未获取到影片信息"))
        continue
    translated = []
    if movie.title and needs_translation(movie.title):
        movie.title = translator.translate(movie.title, names=movie.actresses)
        translated.append("标题")
    if movie.plot and needs_translation(movie.plot):
        movie.plot = translator.translate(movie.plot, names=movie.actresses)
        translated.append("简介")
    from javflow.organize import strip_actress_suffix

    movie.title = strip_actress_suffix(movie.title, movie.actresses)
    item = type("Item", (), {})()
    item.video = video
    item.movie = movie
    item.destination = settings.library_dir / "演员" / f"[{num}] 标题"
    item.library = settings.library_dir
    item.cover_bytes = 1_234_567
    item.translated = translated
    item.elapsed = 9.4
    print(render_scrape_item(index, 2, item))
    print()
