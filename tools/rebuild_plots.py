"""用 FANZA（缺则 JAV321）重建全库简介，纠正串片/错误简介。

用法：
    python tools/rebuild_plots.py            # 预览
    python tools/rebuild_plots.py --apply    # 写回（改前备份）
"""

from __future__ import annotations

import json
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.http import HttpClient  # noqa: E402
from javflow.models import VideoId  # noqa: E402
from javflow.polish import is_junk_plot  # noqa: E402
from javflow.scrapers.fanza import FanzaScraper  # noqa: E402
from javflow.scrapers.jav321 import Jav321Scraper  # noqa: E402
from javflow.tidy import scan_films  # noqa: E402
from javflow.translate import Translator, needs_translation  # noqa: E402

LIBRARY = Path(r"G:\电影\小电影")
CACHE = Path(r"G:\电影\jav\.cache\rebuild")
BACKUP = Path(r"G:\电影\jav\logs") / f"rebuild-{time.strftime('%Y%m%d-%H%M%S')}"
WORKERS = 4


def fetch(num: str, client: HttpClient, actresses: tuple[str, ...] = (), added_at: float = 0.0) -> dict:
    path = CACHE / f"{num}.json"
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if "cid" in cached:  # 旧缓存没有 cid，重新取一次
                return cached
        except (OSError, json.JSONDecodeError):
            pass
    record = {"num": num, "source": "", "plot": "", "cid": "", "name": ""}
    try:
        movie = FanzaScraper().fetch(client, VideoId(num=num, raw=num, actresses=actresses,
                                                     added_at=added_at))
        if movie and movie.plot:
            record.update(source="fanza", plot=movie.plot, name=movie.title,
                          cid=movie.sources.get("fanza_cid", ""))
    except Exception:  # noqa: BLE001 - FANZA 没有就换 JAV321
        pass
    if not record["plot"]:
        try:
            movie = Jav321Scraper().fetch(client, VideoId(num=num, raw=num))
            if movie and movie.plot:
                record.update(source="jav321", plot=movie.plot, name=movie.title)
        except Exception:  # noqa: BLE001
            pass
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return record


def main(apply: bool) -> int:
    films = [f for f in scan_films(LIBRARY) if f.num and f.nfo]
    client = HttpClient(proxy="http://127.0.0.1:7890", timeout=25, retries=2, interval=0.8)
    translator = Translator(
        HttpClient(proxy="http://127.0.0.1:7890", timeout=25, retries=2, interval=0.35),
        engine="google",
    )
    BACKUP.mkdir(parents=True, exist_ok=True)
    print(f"需要重建 {len(films)} 部", flush=True)

    changed = cleared = skipped = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {
            pool.submit(fetch, film.num, client, tuple(film.actresses),
                        film.videos[0].stat().st_ctime if film.videos else 0.0): film
            for film in films
        }
        done = 0
        for future in as_completed(futures):
            film = futures[future]
            done += 1
            try:
                record = future.result()
            except Exception as exc:  # noqa: BLE001
                print(f"{film.num} ERR {exc}", flush=True)
                continue
            plot = (record.get("plot") or "").strip()
            current = (film.nfo.plot or "").strip()
            if plot and needs_translation(plot):
                plot = translator.translate(plot, names=film.actresses)
            if not plot:
                # 两个来源都没有简介：只有原本就是页头垃圾时才清空
                if current and is_junk_plot(current, film.nfo.title):
                    plot = ""
                else:
                    skipped += 1
                    continue
            if plot == current:
                skipped += 1
                continue
            status = "补" if not current else "改"
            print(f"[{done}/{len(films)}] {film.num} {status}（{record.get('source') or '无来源'}）"
                  f"{current[:30]} -> {plot[:30]}", flush=True)
            if plot:
                changed += 1
            else:
                cleared += 1
            if not apply:
                continue
            backup = BACKUP / film.folder.relative_to(LIBRARY) / film.nfo.path.name
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                backup.write_bytes(film.nfo.path.read_bytes())
            root = ET.parse(film.nfo.path).getroot()
            node = root.find("plot")
            if plot:
                if node is None:
                    node = ET.SubElement(root, "plot")
                node.text = plot
            elif node is not None:
                root.remove(node)
            ET.indent(root, space="  ")
            temp = film.nfo.path.with_suffix(".nfo.tmp")
            temp.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
            temp.replace(film.nfo.path)

    print(f"changed={changed} cleared={cleared} skipped={skipped} backup={BACKUP if apply else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
