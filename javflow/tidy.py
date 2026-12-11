"""媒体库整理：规范化番号与演员、去重、清理孤儿目录、重排目录。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .http import HttpClient, HttpError
from .models import VideoId
from .organize import safe_component
from .scanner import VIDEO_EXTENSIONS
from .translate import needs_translation

logger = logging.getLogger("javflow.tidy")

#: 番号后常见的字幕/版本后缀（-C 表示中文字幕，不属于番号）
_NUM_SUFFIX = re.compile(
    r"(?:^|(?<=[0-9]))[-_ ]?(?:C|CH|UC|CC|U|UNCENSORED|LEAK|HD|4K)$", re.IGNORECASE
)
_BRACKET = re.compile(r"^\[([^\]]+)\]")
_VIDEO_SUFFIXES = {item.lower() for item in VIDEO_EXTENSIONS}


def base_num(text: str) -> str:
    """把 ``STARS-525-C`` / ``stars-525 ch`` 归一成 ``STARS-525``。"""
    value = (text or "").strip().upper()
    previous = None
    while previous != value:
        previous = value
        value = _NUM_SUFFIX.sub("", value).strip()
    return re.sub(r"\s+", "", value)


@dataclass
class Nfo:
    path: Path
    title: str = ""
    original_title: str = ""
    plot: str = ""
    actors: list[str] = field(default_factory=list)
    num: str = ""
    premiered: str = ""
    genres: list[str] = field(default_factory=list)
    studio: str = ""
    set_name: str = ""
    rating: str = ""
    duration: str = ""
    dateadded: str = ""
    raw_error: str = ""


@dataclass
class LibraryFilm:
    folder: Path
    code: str
    num: str
    created: float
    modified: float
    videos: list[Path]
    images: list[Path]
    nfo: Nfo | None

    @property
    def parent(self) -> str:
        return self.folder.parent.name

    @property
    def rel(self) -> str:
        return f"{self.parent}\\{self.folder.name}" if self.parent else self.folder.name

    @property
    def video_size(self) -> int:
        return sum(path.stat().st_size for path in self.videos)

    @property
    def added_time(self) -> float:
        """添加时间：取视频文件最早的创建时间（Emby 的 DateCreated 来源）。"""
        try:
            return min(path.stat().st_ctime for path in self.videos)
        except OSError:
            return self.created

    @property
    def actresses(self) -> list[str]:
        return list(self.nfo.actors) if self.nfo else []


def parse_nfo(path: Path) -> Nfo:
    nfo = Nfo(path=path)
    try:
        root = ElementTree.parse(path).getroot()
    except (ElementTree.ParseError, OSError) as exc:
        nfo.raw_error = str(exc)
        return nfo
    nfo.title = (root.findtext("title") or "").strip()
    nfo.original_title = (root.findtext("originaltitle") or "").strip()
    nfo.plot = (root.findtext("plot") or "").strip()
    nfo.premiered = (root.findtext("premiered") or "").strip()
    nfo.studio = (root.findtext("studio") or "").strip()
    nfo.rating = (root.findtext("rating") or "").strip()
    nfo.duration = (root.findtext("runtime") or "").strip()
    nfo.dateadded = (root.findtext("dateadded") or "").strip()
    nfo.set_name = (root.findtext("set/name") or "").strip()
    nfo.actors = [
        (actor.findtext("name") or "").strip()
        for actor in root.findall("actor")
        if (actor.findtext("name") or "").strip()
    ]
    nfo.genres = [(g.text or "").strip() for g in root.findall("genre") if (g.text or "").strip()]
    for uid in root.findall("uniqueid"):
        if (uid.get("type") or "") == "num" and (uid.text or "").strip():
            nfo.num = base_num(uid.text)
    return nfo


def scan_films(library: Path) -> list[LibraryFilm]:
    """扫出所有含视频的影片目录（不去重，孤儿目录单独统计）。"""
    films: list[LibraryFilm] = []
    suffixes = {item.lower() for item in VIDEO_EXTENSIONS}
    for directory in sorted(p for p in library.rglob("*") if p.is_dir()):
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        videos = [p for p in entries if p.is_file() and p.suffix.lower() in suffixes]
        if not videos:
            continue
        images = [p for p in entries if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png"}]
        nfos = sorted(p for p in entries if p.is_file() and p.suffix.lower() == ".nfo")
        nfo = parse_nfo(nfos[0]) if nfos else None
        match = _BRACKET.match(directory.name)
        code = base_num(match.group(1)) if match else ""
        num = (nfo.num if nfo and nfo.num else "") or code
        if not num:
            num = base_num(directory.name) if re.match(r"^[A-Za-z]{2,6}-?\d", directory.name) else ""
        stat = directory.stat()
        films.append(LibraryFilm(
            folder=directory,
            code=code,
            num=num,
            created=stat.st_ctime,
            modified=stat.st_mtime,
            videos=videos,
            images=images,
            nfo=nfo,
        ))
    return films


def orphan_dirs(library: Path, films: Iterable[LibraryFilm]) -> list[Path]:
    """有 NFO/图片但没有任何视频的目录（旧命名残留）。"""
    used = {film.folder for film in films}
    result: list[Path] = []
    for directory in sorted(p for p in library.rglob("*") if p.is_dir()):
        if directory in used:
            continue
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        if any(p.is_file() and p.suffix.lower() == ".nfo" for p in entries):
            result.append(directory)
    return result


# ---------------------------------------------------------------- 抓取演员


def cast_cache_path(cache_dir: Path, num: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", num)
    return cache_dir / f"{safe}.json"


def load_cached_cast(cache_dir: Path, num: str) -> dict | None:
    path = cast_cache_path(cache_dir, num)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("num") != num:
        return None
    return data


def harvest_casts(
    films: Iterable[LibraryFilm],
    client: HttpClient,
    cache_dir: Path,
    *,
    scraper=None,
    progress: Callable[[int, int, str], None] | None = None,
    retry_pause: float = 8.0,
    dry_run: bool = False,
) -> dict[str, dict]:
    """逐番号请求 JAV321，缓存演员/简介；返回 ``num -> 记录``。"""
    from .scrapers.jav321 import Jav321Scraper

    scraper = scraper or Jav321Scraper()
    cache_dir.mkdir(parents=True, exist_ok=True)
    nums: list[str] = []
    for film in films:
        if film.num and film.num not in nums:
            nums.append(film.num)

    records: dict[str, dict] = {}
    pending = [num for num in nums if load_cached_cast(cache_dir, num) is None]
    total = len(nums)
    done = total - len(pending)

    for num in nums:
        cached = load_cached_cast(cache_dir, num)
        if cached is not None:
            records[num] = cached

    for num in pending:
        record = _fetch_one(scraper, client, num, retry_pause)
        if record is None:
            record = {"num": num, "found": False, "actresses": [], "plot": "", "title": "",
                      "error": "fetch failed"}
        records[num] = record
        if not dry_run:
            cast_cache_path(cache_dir, num).write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8")
        done += 1
        if progress:
            progress(done, total, num)
    return records


_TITLE_PREFIX = re.compile(r"^[A-Za-z0-9]+-\d+[A-Za-z]?\s+")


@dataclass
class FilmPlan:
    film: LibraryFilm
    num: str
    actresses: list[str]
    title: str
    plot: str
    write_nfo: bool
    target: Path | None
    reasons: list[str] = field(default_factory=list)

    @property
    def moving(self) -> bool:
        return self.target is not None


@dataclass
class TidyPlan:
    films: list[FilmPlan] = field(default_factory=list)
    orphans: list[Path] = field(default_factory=list)
    duplicates: list[tuple[LibraryFilm, LibraryFilm]] = field(default_factory=list)

    @property
    def moves(self) -> list[FilmPlan]:
        return [item for item in self.films if item.target is not None]

    @property
    def rewrites(self) -> list[FilmPlan]:
        return [item for item in self.films if item.write_nfo]


def _clean_title(raw: str) -> str:
    text = (raw or "").strip()
    stripped = _TITLE_PREFIX.sub("", text, count=1)
    return stripped.strip() or text


def _dedupe(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        name = (value or "").strip()
        if name and name not in result:
            result.append(name)
    return result


def folder_actress(actresses: list[str]) -> str:
    """目录名：演员按名字排序，保证同一组演员只对应一个目录。"""
    names = sorted(_dedupe(actresses))
    return safe_component(", ".join(names), 120) if names else "#未知女优"


def build_plan(
    library: Path,
    films: Iterable[LibraryFilm],
    casts: dict[str, dict],
    translator,
    *,
    max_title: int = 80,
    translate: bool = True,
) -> TidyPlan:
    """计算每部影片的目标目录与新 NFO 内容（不改动文件）。"""
    films = list(films)
    plan = TidyPlan(orphans=orphan_dirs(library, films))
    for film in films:
        cast = casts.get(film.num) or {}
        found = bool(cast.get("found"))
        old_actors = film.actresses
        cast_actors = _dedupe(cast.get("actresses") or []) if found else []
        # 抓取到演员才替换；抓取到了但没列演员（合辑/素人）时保留原有信息
        actresses = cast_actors or old_actors

        title_old = _clean_title(film.nfo.title if film.nfo else film.folder.name)
        title = title_old
        # 标题里的演员名常带假名，判断是否需要翻译时先剔掉，否则会反复重译
        check_text = title_old
        for actress in (film.actresses or []):
            if actress:
                check_text = check_text.replace(actress, "")
        if not title or (translate and needs_translation(check_text)):
            candidate = (cast.get("title") if found else "") or (film.nfo.original_title if film.nfo else "")
            if candidate:
                title = translator.translate(candidate, names=film.actresses) if translate and needs_translation(candidate) else candidate
        title = title.strip()

        plot = (film.nfo.plot if film.nfo else "").strip()
        # 简介由 polish / fanza 阶段负责，tidy 只用现有内容，避免把旧的缓存简介写回来

        reasons: list[str] = []
        if not film.num:
            plan.films.append(FilmPlan(film, "", old_actors, title_old, plot, False, None, ["无番号"]))
            continue
        if found and actresses != old_actors:
            reasons.append("演员规范化")
        if not film.nfo:
            reasons.append("补 NFO")
        if film.nfo and film.nfo.num and film.nfo.num != film.num:
            reasons.append("番号归一")
        if title != title_old:
            reasons.append("标题修正")
        if plot and not (film.nfo.plot if film.nfo else ""):
            reasons.append("补简介")
        if not (film.nfo and film.nfo.dateadded) or (
            film.nfo and film.nfo.dateadded != _format_added(film)
        ):
            reasons.append("补添加时间")

        folder_name = f"[{film.num}] {safe_component(title, max_title)}" if title else f"[{film.num}]"
        directory = folder_actress(actresses) if actresses else (film.parent or "#未知女优")
        target = library / directory / folder_name
        if os.path.normcase(str(target)) == os.path.normcase(str(film.folder)):
            target = None
        plan.films.append(FilmPlan(film, film.num, actresses, title, plot, bool(reasons), target, reasons))

    plan.duplicates = _find_duplicates(plan.films)
    return plan


def _find_duplicates(plans: list[FilmPlan]) -> list[tuple[LibraryFilm, LibraryFilm]]:
    groups: dict[str, list[FilmPlan]] = {}
    for item in plans:
        if item.num:
            groups.setdefault(item.num, []).append(item)
    duplicates: list[tuple[LibraryFilm, LibraryFilm]] = []
    for num, items in groups.items():
        if len(items) < 2:
            continue
        items = sorted(items, key=lambda item: item.film.video_size, reverse=True)
        keep = items[0]
        for drop in items[1:]:
            duplicates.append((drop.film, keep.film))
    return duplicates


def render_nfo(plan: FilmPlan) -> bytes:
    """在原有 NFO 上就地更新标题/简介/演员/日期，保留其余字段。"""
    nfo = plan.film.nfo
    root: ElementTree.Element | None = None
    if nfo and nfo.path.is_file():
        try:
            root = ElementTree.parse(nfo.path).getroot()
        except (ElementTree.ParseError, OSError):
            root = None
    created = root is None
    if root is None:
        root = ElementTree.Element("movie")

    _set_text(root, "title", f"{plan.num} {plan.title}".strip())
    if plan.plot:
        _set_text(root, "plot", plan.plot)
    _set_uniqueid(root, plan.num)
    _replace_actors(root, plan.actresses)
    _set_text(root, "dateadded", _format_added(plan.film))
    if created:
        ElementTree.SubElement(root, "mpaa").text = "NC-17"
        for actress in plan.actresses:
            actor = ElementTree.SubElement(root, "actor")
            actor.append(_element("name", actress))
    ElementTree.indent(root, space="  ")
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def _set_text(root: ElementTree.Element, tag: str, text: str) -> ElementTree.Element:
    node = root.find(tag)
    if node is None:
        node = ElementTree.SubElement(root, tag)
    node.text = text
    return node


def _set_uniqueid(root: ElementTree.Element, num: str) -> None:
    for node in list(root.findall("uniqueid")):
        if (node.get("type") or "") == "num":
            node.text = num
            return
    node = ElementTree.Element("uniqueid", type="num", default="true")
    node.text = num
    root.insert(0, node)


def _replace_actors(root: ElementTree.Element, actresses: list[str]) -> None:
    existing = list(root.findall("actor"))
    index = list(root).index(existing[0]) if existing else len(root)
    for node in existing:
        root.remove(node)
    for offset, actress in enumerate(actresses):
        actor = ElementTree.Element("actor")
        actor.append(_element("name", actress))
        root.insert(index + offset, actor)


def _element(tag: str, text: str) -> ElementTree.Element:
    node = ElementTree.Element(tag)
    node.text = text
    return node


def _format_added(film: LibraryFilm) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(film.added_time))


def _fetch_one(scraper, client: HttpClient, num: str, retry_pause: float) -> dict | None:
    miss = {"num": num, "found": False, "actresses": [], "plot": "", "title": ""}
    for attempt in (1, 2):
        try:
            movie = scraper.fetch(client, VideoId(num=num, raw=num))
        except HttpError as exc:
            # 404 表示站点没有收录，重试没有意义
            if "HTTP 404" in str(exc):
                return miss
            logger.warning("JAV321 抓取 %s 失败（第 %d 次）：%s", num, attempt, exc)
            movie = None
            if attempt == 1:
                time.sleep(retry_pause)
                continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("JAV321 解析 %s 失败：%s", num, exc)
            return {"num": num, "found": False, "actresses": [], "plot": "", "title": "",
                    "error": str(exc)}
        if movie is None:
            return miss
        if base_num(movie.num or num) != num:
            logger.info("JAV321 返回的番号 %s 与请求 %s 不一致，按未命中处理", movie.num, num)
            return {**miss, "mismatch": movie.num}
        return {
            "num": num,
            "found": True,
            "actresses": movie.actresses,
            "title": movie.title,
            "plot": movie.plot,
            "maker": movie.maker,
            "series": movie.series,
            "date": movie.release_date,
            "duration": movie.duration,
            "cover": movie.cover_url,
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
    return None


# ---------------------------------------------------------------- 执行整理


@dataclass
class TidyReport:
    films: int = 0
    renamed: int = 0
    merged: int = 0
    nfo_written: int = 0
    archived_orphans: int = 0
    archived_duplicates: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    backup_dir: Path | None = None
    archive_dir: Path | None = None
    manifest: list[dict] = field(default_factory=list)


def apply_plan(
    plan: TidyPlan,
    library: Path,
    *,
    backup_root: Path,
    archive_root: Path,
    dry_run: bool = False,
    progress: Callable[[int, int, str], None] | None = None,
) -> TidyReport:
    """按计划备份 NFO、移动影片目录、归档重复与孤儿目录。"""
    report = TidyReport(films=len(plan.films))
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    report.backup_dir = backup_root / f"tidy-nfo-{timestamp}"
    report.archive_dir = archive_root / timestamp

    dropped = {id(drop) for drop, _keep in plan.duplicates}
    todo = [item for item in plan.films if id(item.film) not in dropped]
    total = len(todo) + len(plan.duplicates) + len(plan.orphans)
    done = 0

    # 1) 先归档重复影片与残留目录，避免移动目标落进准备归档的目录
    for drop, keep in plan.duplicates:
        try:
            if not dry_run:
                _archive_dir(drop.folder, library, report.archive_dir)
            report.archived_duplicates += 1
            report.manifest.append({"action": "dedupe", "from": drop.rel, "keep": keep.rel})
        except OSError as exc:
            report.failed.append((drop.rel, f"归档重复失败：{exc}"))
        done += 1
        if progress:
            progress(done, total, f"重复 {drop.folder.name[:20]}")

    for orphan in plan.orphans:
        try:
            if not dry_run and orphan.is_dir() and not _has_video(orphan):
                _archive_dir(orphan, library, report.archive_dir)
            report.archived_orphans += 1
        except OSError as exc:
            report.failed.append((str(orphan.name), f"归档孤儿失败：{exc}"))
        done += 1

    # 2) 重写 NFO，再移动目录
    for item in todo:
        try:
            if item.write_nfo and not dry_run:
                _backup_nfo(item.film, library, report.backup_dir)
                _write_nfo(item)
                report.nfo_written += 1
            if item.target is not None and not dry_run:
                merged = _relocate(item.film.folder, item.target)
                if merged:
                    report.merged += 1
                else:
                    report.renamed += 1
                report.manifest.append({
                    "action": "move",
                    "from": item.film.rel,
                    "to": str(item.target.relative_to(library)),
                    "reasons": item.reasons,
                })
        except OSError as exc:
            report.failed.append((item.film.rel, f"整理失败：{exc}"))
        done += 1
        if progress and (done % 10 == 0 or done == total):
            progress(done, total, item.film.folder.name[:24])

    if not dry_run:
        _prune_empty_dirs(library)
    return report


def _has_video(directory: Path) -> bool:
    return any(
        entry.is_file() and entry.suffix.lower() in _VIDEO_SUFFIXES
        for entry in directory.iterdir()
    )


def _backup_nfo(film: LibraryFilm, library: Path, backup_dir: Path) -> None:
    if film.nfo is None or not film.nfo.path.is_file():
        return
    relative = film.folder.relative_to(library)
    target = backup_dir / relative / film.nfo.path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(film.nfo.path, target)


def _write_nfo(item: FilmPlan) -> None:
    payload = render_nfo(item)
    folder = item.film.folder
    target = item.film.nfo.path if item.film.nfo else folder / "movie.nfo"
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_bytes(payload)
    os.replace(temp, target)


def _relocate(source: Path, target: Path) -> bool:
    """把影片目录移到目标位置；返回是否发生了合并。"""
    if os.path.normcase(str(source)) == os.path.normcase(str(target)):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        os.rename(source, target)
        return False
    _merge_dir(source, target)
    return True


def _merge_dir(source: Path, target: Path) -> None:
    for entry in list(source.iterdir()):
        destination = target / entry.name
        if destination.exists():
            if (entry.is_file() and destination.is_file()
                    and entry.stat().st_size == destination.stat().st_size):
                entry.unlink()
                continue
            destination = _unique_path(destination)
        shutil.move(str(entry), str(destination))
    source.rmdir()


def _unique_path(path: Path) -> Path:
    for index in range(1, 1000):
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate
    return path


def _archive_dir(source: Path, library: Path, archive_dir: Path) -> None:
    relative = source.relative_to(library)
    destination = archive_dir / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination = _unique_path(destination)
    shutil.move(str(source), str(destination))


def _prune_empty_dirs(library: Path) -> None:
    for directory in sorted((p for p in library.rglob("*") if p.is_dir()), reverse=True):
        try:
            if not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            continue
