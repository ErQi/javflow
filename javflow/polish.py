"""存量库润色：修掉抓错的简介、补齐缺失简介，并把标题里的机器翻译错误修正。"""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .http import HttpClient, HttpError
from .models import VideoId
from .translate import Translator, needs_translation

logger = logging.getLogger("javflow.polish")

#: 简介里出现这些词说明抓到的是页头/下载区，不是作品说明
_JUNK_HINTS = re.compile(r"bittorrent|download|dmm|出演者|品番|メーカー", re.IGNORECASE)

#: 标题里常见的机器翻译错误（仅当原文含左侧日文词时才替换）
_TITLE_FIXES = (
    ("中出し", ("一起高潮",), "中出"),
    ("パイズリ", ("派斯里", "奶炮"), "乳交"),
    ("フェラ", ("费拉",), "口交"),
)


@dataclass
class PolishReport:
    scanned: int = 0
    junk_plots: int = 0
    empty_plots: int = 0
    fixed_plots: int = 0
    cleared_plots: int = 0
    fixed_titles: int = 0
    skipped: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    backup_dir: Path | None = None


def is_junk_plot(plot: str, title: str) -> bool:
    """页头行（标题 + 演员 + bittorrent/dmm）或明显不是简介的内容。"""
    text = (plot or "").strip()
    if not text:
        return False
    if _JUNK_HINTS.search(text):
        return True
    core = (title or "").strip()
    core = re.sub(r"^[A-Za-z0-9]+-\d+[A-Za-z]?\s+", "", core)
    return bool(core) and text.startswith(core[:12])


def polish(
    library: Path,
    client: HttpClient,
    translator: Translator,
    *,
    backup_root: Path,
    dry_run: bool = False,
    progress: Callable[[int, int, str], None] | None = None,
) -> PolishReport:
    """重新抓取被污染/缺失的简介，并修正标题里的已知翻译错误。"""
    from .scrapers.jav321 import Jav321Scraper
    from .tidy import scan_films

    report = PolishReport()
    films = scan_films(library)
    report.scanned = len(films)
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    report.backup_dir = backup_root / f"polish-{timestamp}"

    candidates = []
    for film in films:
        if film.nfo is None or not film.num:
            continue
        if is_junk_plot(film.nfo.plot, film.nfo.title):
            report.junk_plots += 1
            candidates.append(film)
        elif not film.nfo.plot.strip():
            report.empty_plots += 1
            candidates.append(film)

    scraper = Jav321Scraper()
    if dry_run:
        return report
    total = len(candidates)
    for index, film in enumerate(candidates, start=1):
        if progress:
            progress(index, total, film.num)
        try:
            movie = _fetch(scraper, client, film.num)
        except Exception as exc:  # noqa: BLE001 - 单部失败不影响其它
            logger.warning("重新抓取 %s 失败：%s", film.num, exc)
            report.failed.append((film.num, str(exc)))
            continue
        if movie is None:
            report.failed.append((film.num, "JAV321 未收录"))
            continue

        plot = (movie.plot or "").strip()
        if plot and needs_translation(plot):
            plot = translator.translate(plot, names=film.actresses)
        title = film.nfo.title
        fixed_title = fix_title(title, movie.title or "")
        changed_title = fixed_title != title
        if plot:
            report.fixed_plots += 1
        else:
            report.cleared_plots += 1
        if changed_title:
            report.fixed_titles += 1
        if dry_run:
            continue
        _update_nfo(film.nfo.path, title=fixed_title if changed_title else None,
                    plot=plot, backup=report.backup_dir / film.folder.relative_to(library) / film.nfo.path.name)
    return report


def fix_title(title: str, japanese: str) -> str:
    """按日文原标题修正标题里的已知机翻错误。"""
    fixed = title
    for term, wrongs, right in _TITLE_FIXES:
        if term not in japanese:
            continue
        for wrong in wrongs:
            if wrong in fixed and right not in fixed:
                fixed = fixed.replace(wrong, right)
    return fixed


def _fetch(scraper, client: HttpClient, num: str):
    for attempt in (1, 2):
        try:
            movie = scraper.fetch(client, VideoId(num=num, raw=num))
        except HttpError as exc:
            if "HTTP 404" in str(exc):
                return None
            if attempt == 1:
                time.sleep(6.0)
                continue
            raise
        if movie is None:
            return None
        return movie
    return None


def _update_nfo(path: Path, *, title: str | None, plot: str, backup: Path) -> None:
    root = ElementTree.parse(path).getroot()
    if title:
        node = root.find("title")
        if node is None:
            node = ElementTree.SubElement(root, "title")
        node.text = title
    node = root.find("plot")
    if plot:
        if node is None:
            node = ElementTree.SubElement(root, "plot")
        node.text = plot
    elif node is not None:
        root.remove(node)
    ElementTree.indent(root, space="  ")
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(ElementTree.tostring(root, encoding="utf-8", xml_declaration=True))
    temp.replace(path)
