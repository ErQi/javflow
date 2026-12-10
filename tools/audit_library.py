"""审计本地媒体库：重复、缺字段、演员名分歧、孤儿文件。

用法：
    python tools/audit_library.py [--library DIR] [--json OUT]

只读，不修改任何文件。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

VIDEO_EXT = {".mp4", ".mkv", ".avi", ".wmv", ".ts", ".mov", ".m4v"}
IMAGE_EXT = {".jpg", ".jpeg", ".png"}
NUM_RE = re.compile(r"^\[?([A-Za-z][A-Za-z0-9]*-\d+[A-Za-z]?)\]?", re.I)


def parse_nfo(path: Path) -> dict:
    data = {"title": "", "originaltitle": "", "plot": "", "actors": [], "genres": [],
            "studio": "", "premiered": "", "num": "", "raw_ok": False}
    try:
        root = ET.parse(path).getroot()
    except Exception as exc:  # noqa: BLE001
        data["error"] = str(exc)
        return data
    data["raw_ok"] = True
    data["title"] = (root.findtext("title") or "").strip()
    data["originaltitle"] = (root.findtext("originaltitle") or "").strip()
    data["plot"] = (root.findtext("plot") or "").strip()
    data["studio"] = (root.findtext("studio") or "").strip()
    data["premiered"] = (root.findtext("premiered") or "").strip()
    data["actors"] = [(a.findtext("name") or "").strip()
                      for a in root.findall("actor") if (a.findtext("name") or "").strip()]
    data["genres"] = [(g.text or "").strip() for g in root.findall("genre") if (g.text or "").strip()]
    for uid in root.findall("uniqueid"):
        if (uid.get("type") or "") == "num" and (uid.text or "").strip():
            data["num"] = uid.text.strip()
    if not data["num"]:
        data["num"] = ""
    return data


def folder_num(name: str) -> str:
    match = NUM_RE.match(name.strip())
    return match.group(1).upper() if match else ""


def scan(library: Path) -> list[dict]:
    films = []
    for directory in sorted(p for p in library.rglob("*") if p.is_dir()):
        videos = [p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT]
        if not videos:
            continue
        nfos = [p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".nfo"]
        nfo = parse_nfo(nfos[0]) if nfos else None
        images = [p.name for p in directory.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT]
        stat = directory.stat()
        rel = directory.relative_to(library)
        films.append({
            "path": str(directory),
            "rel": str(rel),
            "parent": rel.parts[0] if len(rel.parts) > 1 else "",
            "name": directory.name,
            "num": folder_num(directory.name) or (nfo or {}).get("num", ""),
            "ctime": stat.st_ctime,
            "mtime": stat.st_mtime,
            "videos": [{"name": v.name, "size": v.stat().st_size} for v in videos],
            "nfo_count": len(nfos),
            "nfo": nfo,
            "images": images,
            "has_poster": any(i.lower().startswith("poster") for i in images),
        })
    return films


def summarize(library: Path, films: list[dict]) -> dict:
    total = len(films)
    by_num = defaultdict(list)
    for film in films:
        if film["num"]:
            by_num[film["num"]].append(film)

    dup_groups = {k: v for k, v in by_num.items() if len(v) > 1}
    dup_extra = sum(len(v) - 1 for v in dup_groups.values())

    no_plot = [f for f in films if not (f["nfo"] or {}).get("plot")]
    no_actor = [f for f in films if not (f["nfo"] or {}).get("actors")]
    no_nfo = [f for f in films if not f["nfo"]]
    broken_nfo = [f for f in films if f["nfo"] and not f["nfo"].get("raw_ok")]
    no_poster = [f for f in films if not f["has_poster"]]
    multi_video = [f for f in films if len(f["videos"]) > 1]
    multi_nfo = [f for f in films if f["nfo_count"] > 1]
    no_actor_dirs = [f for f in films if f["parent"] in ("#未知女优", "佚名", "麻豆")]

    parents = Counter(f["parent"] for f in films)

    # 演员名分歧：同一父目录下、NFO 演员名与目录名不一致的情况先列出
    actor_names = Counter()
    for film in films:
        for actor in (film["nfo"] or {}).get("actors", []):
            actor_names[actor] += 1

    return {
        "library": str(library),
        "films": total,
        "actress_dirs": len(parents),
        "duplicate_groups": len(dup_groups),
        "duplicate_extra": dup_extra,
        "no_nfo": len(no_nfo),
        "broken_nfo": len(broken_nfo),
        "no_plot": len(no_plot),
        "no_actor": len(no_actor),
        "no_poster": len(no_poster),
        "multi_video": len(multi_video),
        "multi_nfo": len(multi_nfo),
        "no_actor_dirs": len(no_actor_dirs),
        "top_parents": parents.most_common(15),
        "top_actors": actor_names.most_common(20),
        "duplicate_examples": {k: [f["rel"] for f in v] for k, v in list(dup_groups.items())[:15]},
        "no_plot_examples": [f["rel"] for f in no_plot[:15]],
        "no_actor_examples": [f["rel"] for f in no_actor[:15]],
        "missing_nfo_examples": [f["rel"] for f in no_nfo[:15]],
    }


def orphan_nfos(library: Path, films: list[dict]) -> list[str]:
    used = {Path(f["path"]) for f in films}
    orphans = []
    for nfo in library.rglob("*.nfo"):
        if nfo.parent not in used:
            orphans.append(str(nfo.parent.relative_to(library)))
    return sorted(set(orphans))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", default=r"G:\电影\小电影")
    parser.add_argument("--json", default="")
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args(argv)

    library = Path(args.library)
    if not library.is_dir():
        print(f"库不存在：{library}")
        return 2
    films = scan(library)
    report = summarize(library, films)
    report["orphan_dirs"] = orphan_nfos(library, films)
    report["orphan_count"] = len(report["orphan_dirs"])
    report["orphan_examples"] = report["orphan_dirs"][:15]

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": report, "films": films},
                                              ensure_ascii=False), encoding="utf-8")
    if args.detail:
        for film in films:
            print(film["rel"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
