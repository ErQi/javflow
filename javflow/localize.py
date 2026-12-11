"""存量媒体库汉化：把已有 NFO 的标题与简介翻译成中文。"""

from __future__ import annotations

import logging
import re
import threading
import time
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

from .scanner import VIDEO_EXTENSIONS
from .translate import Translator, needs_translation

logger = logging.getLogger("javflow.localize")

_TITLE_PREFIX = re.compile(r"^([A-Za-z0-9]+-\d+)\s+(.*)$", re.S)


@dataclass
class LocalizeReport:
    scanned: int = 0
    translated_titles: int = 0
    translated_plots: int = 0
    skipped: int = 0
    failed: int = 0
    backup_dir: Path | None = None
    failures: list[tuple[Path, str]] = field(default_factory=list)


def localize(
    library: Path,
    translator: Translator,
    logger_: logging.Logger,
    *,
    backup_root: Path,
    progress: Callable[[int, int, str], None] | None = None,
    dry_run: bool = False,
    workers: int = 1,
) -> LocalizeReport:
    """翻译库内影片的 ``title`` 与 ``plot``，写入前备份到 ``backup_root``。

    ``workers`` > 1 时并发处理不同 NFO；同一 HttpClient 的请求间隔由内部锁保证。
    """
    report = LocalizeReport()
    nfo_files = list(_iter_film_nfos(library))
    total = len(nfo_files)
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    report.backup_dir = backup_root
    backup_dir = backup_root / f"localize-backup-{timestamp}"
    lock = threading.Lock()
    done = 0

    def handle(index: int, nfo_path: Path) -> tuple[bool, bool, bool, str]:
        try:
            return (*_process_one(nfo_path, library, backup_dir, translator, dry_run), "")
        except Exception as exc:  # noqa: BLE001 - 单个 NFO 失败不中断整批
            return (False, False, False, str(exc))

    def record(result: tuple[bool, bool, bool, str], nfo_path: Path) -> None:
        nonlocal done
        title_changed, plot_changed, skipped, error = result
        with lock:
            done += 1
            report.translated_titles += int(title_changed)
            report.translated_plots += int(plot_changed)
            report.skipped += int(skipped)
            if error:
                report.failed += 1
                report.failures.append((nfo_path, error))
                logger_.warning("汉化失败 %s：%s", nfo_path, error)
        if progress is not None:
            progress(done, total, nfo_path.parent.name)

    if workers <= 1:
        for index, nfo_path in enumerate(nfo_files, start=1):
            record(handle(index, nfo_path), nfo_path)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(handle, index, nfo_path): nfo_path
                for index, nfo_path in enumerate(nfo_files, start=1)
            }
            for future in as_completed(futures):
                record(future.result(), futures[future])

    report.scanned = total
    return report


def _process_one(
    nfo_path: Path,
    library: Path,
    backup_dir: Path,
    translator: Translator,
    dry_run: bool,
) -> tuple[bool, bool, bool]:
    raw = nfo_path.read_text(encoding="utf-8")
    title, plot = _read_fields(nfo_path)
    actors = _read_actors(nfo_path)
    new_title = _translate_title(title, translator, actors)
    new_plot = translator.translate(plot, names=actors) if plot and needs_translation(plot) else plot

    title_changed = new_title != title
    plot_changed = new_plot != plot
    if not title_changed and not plot_changed:
        return (False, False, True)
    if dry_run:
        return (title_changed, plot_changed, False)

    backup = backup_dir / Path(*nfo_path.relative_to(library).parts)
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        backup.write_text(raw, encoding="utf-8")

    updated = raw
    if title_changed:
        updated = _replace_tag(updated, "title", new_title)
    if plot_changed:
        updated = _replace_tag(updated, "plot", new_plot)
    nfo_path.write_text(updated, encoding="utf-8")
    return (title_changed, plot_changed, False)


def _iter_film_nfos(library: Path):
    """只处理“有视频 + 有 NFO”的真实影片目录，跳过已删影片的残留 NFO。"""
    for nfo_path in sorted(library.rglob("*.nfo")):
        directory = nfo_path.parent
        try:
            has_video = any(
                entry.suffix.lower() in VIDEO_EXTENSIONS for entry in directory.iterdir() if entry.is_file()
            )
        except OSError:
            continue
        if has_video:
            yield nfo_path


def _read_fields(nfo_path: Path) -> tuple[str, str]:
    root = ElementTree.parse(nfo_path).getroot()
    title = (root.findtext("title") or "").strip()
    plot = (root.findtext("plot") or "").strip()
    return title, plot


def _translate_title(title: str, translator: Translator, names: tuple | list = ()) -> str:
    if not title:
        return title
    match = _TITLE_PREFIX.match(title)
    prefix, body = (match.group(1), match.group(2)) if match else ("", title)
    check = body
    for name in names:
        if name:
            check = check.replace(name, "")
    if not body or not needs_translation(check):
        return title
    translated = translator.translate(body, names=names)
    if translated == body:
        return title
    return f"{prefix} {translated}".strip() if prefix else translated


def _read_actors(nfo_path: Path) -> list[str]:
    """读取 NFO 里的演员名，翻译时原样保留。"""
    try:
        tree = ElementTree.parse(nfo_path)
    except (ElementTree.ParseError, OSError):
        return []
    names: list[str] = []
    for actor in tree.getroot().findall("actor"):
        name = (actor.findtext("name") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def _replace_tag(text: str, tag: str, value: str) -> str:
    pattern = re.compile(rf"<{re.escape(tag)}>.*?</{re.escape(tag)}>", re.S)
    replacement = f"<{tag}>{escape(value)}</{tag}>"
    if pattern.search(text):
        return pattern.sub(lambda _: replacement, text, count=1)
    return text.replace("</movie>", f"  {replacement}\n</movie>")
