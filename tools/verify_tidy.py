"""整理后的核对：影片数、演员目录、Emby 人员与日期。"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.config import load_settings  # noqa: E402
from javflow.emby import EmbyClient  # noqa: E402
from javflow.tidy import scan_films  # noqa: E402

settings = load_settings()
library = settings.library_dir
films = scan_films(library)
print(f"影片目录：{len(films)}")
print(f"演员目录：{len({f.parent for f in films})}")
missing_plot = [f for f in films if not (f.nfo.plot if f.nfo else "")]
missing_actor = [f for f in films if not f.actresses]
without_date = [f for f in films if not (f.nfo.dateadded if f.nfo else "")]
codes = Counter(f.num for f in films if f.num)
dups = {num: count for num, count in codes.items() if count > 1}
print(f"缺简介 {len(missing_plot)}；缺演员 {len(missing_actor)}；无 dateadded {len(without_date)}")
print(f"重复番号：{dups}")

client = EmbyClient(settings.emby.host, settings.emby.api_key)
lib = client.find_library(library)
persons = client.persons(lib.id)
print(f"Emby：影片 Person {len(persons)} 人")

payload = client._request("/Items", params={
    "ParentId": lib.id, "Recursive": "true", "IncludeItemTypes": "Movie",
    "Limit": 5, "Fields": "Path,DateCreated", "SortBy": "DateCreated", "SortOrder": "Ascending",
})
for item in payload.get("Items") or []:
    folder = Path(item.get("Path", "")).parent
    created = item.get("DateCreated", "")[:19]
    print(f"  {created} | {folder.parent.name} | {folder.name[:60]}")

suspects = ["安位薫", "安位カヲル", "天馬唯", "天馬ゆい", "神宮寺奈緒", "神宮寺ナオ",
            "七澤美亞", "七沢みあ", "黑川堇", "黒川すみれ"]
names = {person.name for person in persons}
for name in suspects:
    print(f"  person {name}: {'有' if name in names else '无'}")
