"""按内置词库纠正全库 NFO 的标题与简介（不重译，只换术语）。

用本地缓存的**日文原文**当依据（``.cache/rebuild`` → ``.cache/jav321`` → NFO 的 originaltitle），
对已有译文跑一遍 :meth:`javflow.glossary.Glossary.post` 与 ``clean``，所以只动确实译错的说法。

用法：
    python tools/apply_glossary.py                    # 预览
    python tools/apply_glossary.py --apply            # 写回（改前备份）
    python tools/apply_glossary.py --apply --rename   # 同时按新标题重命名目录
"""

from __future__ import annotations

import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.glossary import Glossary, strip_code  # noqa: E402
from javflow.organize import safe_component  # noqa: E402
from javflow.tidy import scan_films  # noqa: E402

LIBRARY = Path(r"G:\电影\小电影")
CACHE = Path(r"G:\电影\jav\.cache")
BACKUP = Path(r"G:\电影\jav\logs") / f"glossary-{time.strftime('%Y%m%d-%H%M%S')}"


def load_source(num: str) -> tuple[str, str]:
    """取该番号的日文标题与日文简介（缓存里有什么用什么）。"""
    title = ""
    plot = ""
    rebuild = CACHE / "rebuild" / f"{num}.json"
    if rebuild.is_file():
        try:
            data = json.loads(rebuild.read_text(encoding="utf-8"))
            title = (data.get("name") or "").strip()
            plot = (data.get("plot") or "").strip()
        except (OSError, json.JSONDecodeError):
            pass
    jav321 = CACHE / "jav321" / f"{num}.json"
    if jav321.is_file():
        try:
            data = json.loads(jav321.read_text(encoding="utf-8"))
            title = title or (data.get("title") or "").strip()
            plot = plot or (data.get("plot") or "").strip()
        except (OSError, json.JSONDecodeError):
            pass
    return title, plot


def snippet(old: str, new: str, width: int = 30) -> str:
    """只截第一处差异附近的片段，方便在控制台核对。"""
    index = 0
    while index < min(len(old), len(new)) and old[index] == new[index]:
        index += 1
    start = max(0, index - 6)
    return f"{old[start:start + width]} -> {new[start:start + width]}"


def write_nfo(path: Path, title: str, plot: str) -> None:
    root = ET.parse(path).getroot()
    node = root.find("title")
    if node is None:
        node = ET.SubElement(root, "title")
    node.text = title
    if plot:
        plot_node = root.find("plot")
        if plot_node is None:
            plot_node = ET.SubElement(root, "plot")
        plot_node.text = plot
    ET.indent(root, space="  ")
    temp = path.with_suffix(".nfo.tmp")
    temp.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    temp.replace(path)


def main(apply: bool, rename: bool) -> int:
    films = [film for film in scan_films(LIBRARY) if film.num and film.nfo]
    glossary = Glossary()
    BACKUP.mkdir(parents=True, exist_ok=True)
    print(f"扫描 {len(films)} 部", flush=True)

    changed = renamed = 0
    for film in films:
        title = (film.nfo.title or "").strip()
        plot = (film.nfo.plot or "").strip()
        ja_title, ja_plot = load_source(film.num)
        source_title = ja_title or (film.nfo.original_title or "")

        body = strip_code(title)
        new_body = glossary.post(body, source_title)
        new_body = glossary.clean(new_body)
        new_body = re.sub(r"\s{2,}", " ", new_body).strip()
        new_title = f"{film.num} {new_body}".strip()
        new_plot = glossary.post(plot, ja_plot) if (plot and ja_plot) else plot

        title_changed = new_title != title
        plot_changed = new_plot != plot
        if not title_changed and not plot_changed:
            continue

        changed += 1
        print(f"[{changed}] {film.num} {film.folder.name[:40]}", flush=True)
        if title_changed:
            print(f"    标题 {snippet(title, new_title)}", flush=True)
        if plot_changed:
            print(f"    简介 {snippet(plot, new_plot)}", flush=True)

        if not apply:
            continue
        backup = BACKUP / film.folder.relative_to(LIBRARY) / film.nfo.path.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            backup.write_bytes(film.nfo.path.read_bytes())
        write_nfo(film.nfo.path, new_title, new_plot)

        if rename and title_changed:
            folder_name = f"[{film.num}] {safe_component(new_body, 80)}"
            target = film.folder.parent / folder_name
            if target.exists():
                print(f"    目录已存在，跳过重命名：{folder_name}", flush=True)
            else:
                try:
                    film.folder.rename(target)
                    renamed += 1
                except OSError as exc:
                    print(f"    重命名失败：{exc}", flush=True)

    print(f"changed={changed} renamed={renamed} backup={BACKUP if apply else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv, "--rename" in sys.argv))
