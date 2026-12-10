"""本地文件与媒体库盘点。"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path

#: 失败/临时目录，扫描时忽略（兼容旧版本留下的目录）
STAGE_DIRNAME = "_javflow_stage"
FAILED_DIRNAME = "#整理失败"

VIDEO_EXTENSIONS = (
    ".3gp", ".avi", ".f4v", ".flv", ".iso", ".m2ts", ".m4v", ".mkv", ".mov",
    ".mp4", ".mpeg", ".mpg", ".rm", ".rmvb", ".strm", ".ts", ".vob", ".webm", ".wmv",
)
DEFAULT_IGNORED = (r"^\.", r"^#recycle$", r"^#不要扫描$")
DEFAULT_MIN_SIZE = 100 * 1024 * 1024


@dataclass(frozen=True)
class MediaFile:
    path: Path
    size: int
    mtime: float


@dataclass
class InputScan:
    files: list[MediaFile] = field(default_factory=list)
    skipped_small: int = 0
    skipped_nfo_dirs: int = 0

    @property
    def total_size(self) -> int:
        return sum(item.size for item in self.files)


@dataclass
class LibraryStats:
    films: int = 0
    actresses: dict[str, int] = field(default_factory=dict)
    missing_nfo_dirs: int = 0
    missing_nfo_samples: list[Path] = field(default_factory=list)
    bad_nfo: int = 0
    orphan_nfo_dirs: int = 0
    orphan_nfo_samples: list[Path] = field(default_factory=list)

    @property
    def actress_count(self) -> int:
        return len(self.actresses)


def _compile_ignored(patterns: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile("|".join(patterns)) if patterns else re.compile(r"(?!x)x")


def _has_nfo(directory: Path) -> bool:
    try:
        with os.scandir(directory) as entries:
            return any(entry.name.lower().endswith(".nfo") for entry in entries if entry.is_file())
    except OSError:
        return False


def scan_input(
    root: Path,
    *,
    extensions: tuple[str, ...] = VIDEO_EXTENSIONS,
    minimum_size: int = DEFAULT_MIN_SIZE,
    ignored_patterns: tuple[str, ...] = DEFAULT_IGNORED,
    skip_nfo_dir: bool = True,
) -> InputScan:
    """扫描待整理目录。"""
    result = InputScan()
    patterns = tuple(ignored_patterns) + (
        rf"^{re.escape(STAGE_DIRNAME)}$",
        rf"^{re.escape(FAILED_DIRNAME)}$",
    )
    ignored = _compile_ignored(patterns)
    extensions = tuple(item.lower() for item in extensions)
    if not root.is_dir():
        return result

    for dirpath, dirnames, filenames in os.walk(root):
        for name in list(dirnames):
            if ignored.match(name):
                dirnames.remove(name)
                continue
            if skip_nfo_dir and _has_nfo(Path(dirpath) / name):
                dirnames.remove(name)
                result.skipped_nfo_dirs += 1

        for filename in filenames:
            if Path(filename).suffix.lower() not in extensions:
                continue
            full_path = Path(dirpath) / filename
            try:
                stat = full_path.stat()
            except OSError:
                continue
            if stat.st_size < minimum_size:
                result.skipped_small += 1
                continue
            result.files.append(MediaFile(path=full_path, size=stat.st_size, mtime=stat.st_mtime))

    result.files.sort(key=lambda item: str(item.path).lower())
    return result


def parse_nfo_actresses(nfo_path: Path) -> list[str]:
    tree = ElementTree.parse(nfo_path)
    names: list[str] = []
    for actor in tree.getroot().iter("actor"):
        name_node = actor.find("name")
        if name_node is not None and name_node.text:
            name = name_node.text.strip()
            if name and name not in names:
                names.append(name)
    return names


def scan_library(root: Path, *, sample_limit: int = 10) -> LibraryStats:
    """统计媒体库影片与演员；只有“视频 + NFO”都在的目录才算一部影片。"""
    stats = LibraryStats()
    video_suffixes = set(VIDEO_EXTENSIONS)

    for dirpath, _dirnames, filenames in os.walk(root):
        directory = Path(dirpath)
        lower_names = [name.lower() for name in filenames]
        nfo_files = [name for name in filenames if name.lower().endswith(".nfo")]
        has_video = any(Path(name).suffix.lower() in video_suffixes for name in lower_names)

        if has_video and not nfo_files:
            stats.missing_nfo_dirs += 1
            if len(stats.missing_nfo_samples) < sample_limit:
                stats.missing_nfo_samples.append(directory)

        if nfo_files and not has_video:
            stats.orphan_nfo_dirs += 1
            if len(stats.orphan_nfo_samples) < sample_limit:
                stats.orphan_nfo_samples.append(directory)
            continue
        if not has_video:
            continue

        for nfo_name in nfo_files:
            try:
                actresses = parse_nfo_actresses(directory / nfo_name)
            except (ElementTree.ParseError, OSError):
                stats.bad_nfo += 1
                continue
            stats.films += 1
            for name in actresses:
                stats.actresses[name] = stats.actresses.get(name, 0) + 1
    return stats


def human_size(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"
