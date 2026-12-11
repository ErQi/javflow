"""修标题：把人名罗马字换回原名，再按术语表纠正机翻错误（不重译整句）。"""

from __future__ import annotations

import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.glossary import Glossary  # noqa: E402
from javflow.http import HttpClient  # noqa: E402
from javflow.tidy import scan_films  # noqa: E402

LIBRARY = Path(r"G:\电影\小电影")
CACHE = Path(r"G:\电影\jav\.cache\jav321")
ROMAJI = Path(r"G:\电影\jav\.cache\romaji.json")
BACKUP = Path(r"G:\电影\jav\logs") / f"fix-title-{time.strftime('%Y%m%d-%H%M%S')}"
CODE = re.compile(r"^[A-Za-z0-9]+-\d+[A-Za-z]?\s*")


def google_romaji(client: HttpClient, name: str) -> str:
    response = client.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "ja", "tl": "en", "dt": "t", "q": name},
    )
    data = response.json()
    return "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()


def load_romaji(client: HttpClient, names: list[str]) -> dict[str, str]:
    data: dict[str, str] = {}
    if ROMAJI.is_file():
        try:
            data = json.loads(ROMAJI.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    missing = [name for name in names if name not in data]
    for index, name in enumerate(missing, start=1):
        try:
            data[name] = google_romaji(client, name)
        except Exception:  # noqa: BLE001
            data[name] = ""
        if index % 20 == 0:
            ROMAJI.parent.mkdir(parents=True, exist_ok=True)
            ROMAJI.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  罗马字 {index}/{len(missing)}", flush=True)
    ROMAJI.parent.mkdir(parents=True, exist_ok=True)
    ROMAJI.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def replace_romanized(title: str, name: str, roman: str) -> str:
    """把标题里的罗马字人名换回原名（支持词序颠倒、大小写不同）。"""
    roman = (roman or "").strip()
    if not roman or not name:
        return title
    # 1) 整串匹配
    for variant in {roman, roman.replace(" ", "")}:
        if len(variant) >= 5 and variant.lower() in title.lower():
            return re.sub(re.escape(variant), name, title, flags=re.IGNORECASE)
    # 2) 词窗匹配（Google 常把人名颠倒成 Umi Yakake / Nanasawa Mia）
    want = sorted(token.lower() for token in re.findall(r"[A-Za-z][A-Za-z'\-]+", roman))
    if len(want) < 2:
        return title
    tokens = list(re.finditer(r"[A-Za-z][A-Za-z'\-]+", title))
    size = len(want)
    for index in range(len(tokens) - size + 1):
        window = tokens[index:index + size]
        got = sorted(token.group(0).lower() for token in window)
        if got != want:
            continue
        gap = title[window[0].end():window[-1].start()]
        if gap.strip(" ・·,，-"):
            continue
        return title[:window[0].start()] + name + title[window[-1].end():]
    return title


def source_for(film, cache_title: str) -> str:
    if film.nfo and film.nfo.original_title:
        return film.nfo.original_title
    return cache_title


def main(apply: bool) -> int:
    films = scan_films(LIBRARY)
    client = HttpClient(proxy="http://127.0.0.1:7890", timeout=25, retries=1, interval=0.4)
    names = sorted({name for film in films for name in film.actresses})
    romaji = load_romaji(client, names)
    glossary = Glossary()
    BACKUP.mkdir(parents=True, exist_ok=True)

    changed = 0
    for film in films:
        if not film.nfo:
            continue
        title = film.nfo.title
        body = CODE.sub("", title).strip()
        cache_title = ""
        path = CACHE / f"{film.num}.json"
        if path.is_file():
            try:
                cache_title = (json.loads(path.read_text(encoding="utf-8")).get("title") or "").strip()
            except (OSError, json.JSONDecodeError):
                cache_title = ""
        source = source_for(film, cache_title)

        new_body = body
        # 1) 罗马字人名 → 原名
        for name in sorted(film.actresses, key=len, reverse=True):
            roman = romaji.get(name, "")
            if roman:
                new_body = replace_romanized(new_body, name, roman)
        # 2) 术语纠正
        new_body = glossary.clean(new_body)
        new_body = glossary.post(new_body, source)
        new_body = re.sub(r"\s{2,}", " ", new_body).strip()
        new_title = f"{film.num} {new_body}".strip() if film.num else new_body
        if new_title == title:
            continue
        print(f"{film.num}: {title[:70]}\n    -> {new_title[:70]}", flush=True)
        changed += 1
        if not apply:
            continue
        backup = BACKUP / film.folder.relative_to(LIBRARY) / film.nfo.path.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            backup.write_bytes(film.nfo.path.read_bytes())
        root = ET.parse(film.nfo.path).getroot()
        node = root.find("title")
        if node is None:
            node = ET.SubElement(root, "title")
        node.text = new_title
        ET.indent(root, space="  ")
        temp = film.nfo.path.with_suffix(".nfo.tmp")
        temp.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        temp.replace(film.nfo.path)

    print(f"changed={changed} backup={BACKUP if apply else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
