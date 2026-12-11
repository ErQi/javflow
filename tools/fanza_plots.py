"""用 FANZA 的作品简介补齐缺失/被清空的简介（日文→中文），可断点续跑。"""

from __future__ import annotations

import json
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.http import HttpClient  # noqa: E402
from javflow.models import VideoId  # noqa: E402
from javflow.polish import is_junk_plot  # noqa: E402
from javflow.scrapers.fanza import FanzaScraper  # noqa: E402
from javflow.tidy import scan_films  # noqa: E402
from javflow.translate import Translator, needs_translation  # noqa: E402

LIBRARY = Path(r"G:\电影\小电影")
CACHE = Path(r"G:\电影\jav\.cache\fanza")
BACKUP = Path(r"G:\电影\jav\logs") / f"fanza-{time.strftime('%Y%m%d-%H%M%S')}"


def main(apply: bool, limit: int | None = None, offset: int = 0) -> int:
    films = scan_films(LIBRARY)
    pool = [f for f in films if f.num and f.nfo and (not f.nfo.plot.strip() or is_junk_plot(f.nfo.plot, f.nfo.title))]
    if offset:
        pool = pool[offset:]
    if limit:
        pool = pool[:limit]
    print(f"候选 {len(pool)} 部", flush=True)

    CACHE.mkdir(parents=True, exist_ok=True)
    client = HttpClient(proxy="http://127.0.0.1:7890", timeout=25, retries=2, interval=1.5)
    translator = Translator(client, engine="google", target="zh-CN")
    scraper = FanzaScraper()

    filled = skipped = failed = 0
    for index, film in enumerate(pool, start=1):
        path = CACHE / f"{film.num}.json"
        if path.is_file():
            record = json.loads(path.read_text(encoding="utf-8"))
        else:
            try:
                movie = scraper.fetch(client, VideoId(num=film.num, raw=film.num,
                                                       actresses=tuple(film.actresses)))
            except Exception as exc:  # noqa: BLE001
                print(f"[{index}/{len(pool)}] {film.num} ERR {str(exc)[:80]}", flush=True)
                failed += 1
                continue
            if movie is None or not movie.plot:
                record = {"num": film.num, "found": False}
                path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                skipped += 1
                print(f"[{index}/{len(pool)}] {film.num} 无简介", flush=True)
                continue
            record = {
                "num": film.num,
                "found": True,
                "title": movie.title,
                "plot": movie.plot,
                "cover": movie.cover_url,
                "maker": movie.maker,
            }
            path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            print(f"[{index}/{len(pool)}] {film.num} 抓到 {len(movie.plot)} 字", flush=True)

        if not record.get("found"):
            skipped += 1
            continue
        plot = record["plot"]
        if needs_translation(plot):
            plot = translator.translate(plot)
        if not apply:
            continue
        root = ET.parse(film.nfo.path).getroot()
        node = root.find("plot")
        if node is None:
            node = ET.SubElement(root, "plot")
        node.text = plot
        ET.indent(root, space="  ")
        backup = BACKUP / film.folder.relative_to(LIBRARY) / film.nfo.path.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            backup.write_bytes(film.nfo.path.read_bytes())
        temp = film.nfo.path.with_suffix(".nfo.tmp")
        temp.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        temp.replace(film.nfo.path)
        filled += 1

    print(f"filled={filled} skipped={skipped} failed={failed} backup={BACKUP if apply else '-'}")
    return 0


if __name__ == "__main__":
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    offset = 0
    if "--offset" in sys.argv:
        offset = int(sys.argv[sys.argv.index("--offset") + 1])
    sys.exit(main("--apply" in sys.argv, limit, offset))
