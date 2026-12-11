"""按“同番号多作品取日期最接近”的结果，修正指定影片的标题/简介/演员。"""

from __future__ import annotations

import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.http import HttpClient  # noqa: E402
from javflow.models import VideoId  # noqa: E402
from javflow.scrapers.fanza import FanzaScraper  # noqa: E402
from javflow.tidy import scan_films  # noqa: E402
from javflow.translate import Translator, needs_translation  # noqa: E402

LIB = Path(r"G:\电影\小电影")
BACKUP = Path(r"G:\电影\jav\logs") / f"fix-id-{time.strftime('%Y%m%d-%H%M%S')}"
NUMS = sys.argv[1:] or ["MIKR-018", "MIKR-014"]


def main() -> int:
    films = {f.num: f for f in scan_films(LIB) if f.num and f.nfo}
    client = HttpClient(proxy="http://127.0.0.1:7890", timeout=25, retries=2, interval=0.5)
    translator = Translator(client, engine="google")
    scraper = FanzaScraper()
    for num in NUMS:
        film = films.get(num)
        if film is None:
            print(num, "not found")
            continue
        added = film.videos[0].stat().st_ctime
        movie = scraper.fetch(client, VideoId(num=num, actresses=tuple(film.actresses), added_at=added))
        if movie is None:
            print(num, "FANZA 无结果")
            continue
        title = translator.translate(movie.title, names=movie.actresses, source=movie.title)
        plot = translator.translate(movie.plot, names=movie.actresses, source=movie.plot) if needs_translation(movie.plot) else movie.plot
        print(f"{num}: {title[:60]} | {movie.release_date} | {movie.actresses}")
        backup = BACKUP / film.folder.relative_to(LIB) / film.nfo.path.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(film.nfo.path.read_bytes())

        root = ET.parse(film.nfo.path).getroot()
        node = root.find("title")
        if node is None:
            node = ET.SubElement(root, "title")
        node.text = f"{num} {title}".strip()
        node = root.find("plot")
        if plot:
            if node is None:
                node = ET.SubElement(root, "plot")
            node.text = plot
        for old in list(root.findall("actor")):
            root.remove(old)
        for actress in movie.actresses:
            actor = ET.SubElement(root, "actor")
            ET.SubElement(actor, "name").text = actress
        ET.indent(root, space="  ")
        temp = film.nfo.path.with_suffix(".nfo.tmp")
        temp.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        temp.replace(film.nfo.path)
    print("backup:", BACKUP)
    return 0


if __name__ == "__main__":
    sys.exit(main())
