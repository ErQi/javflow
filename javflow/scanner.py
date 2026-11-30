"""本地影片文件与媒体库盘点（与 JavSP 的扫描规则保持一致）。"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path

#: 失败隔离使用的目录名，既被自身扫描排除，也被写进 JavSP 的忽略规则
STAGE_DIRNAME = "_javflow_stage"
FAILED_DIRNAME = "#整理失败"


@dataclass(frozen=True)
class MediaFile:
    """待整理的影片文件。"""

    path: Path
    size: int
    mtime: float


@dataclass
class InputScan:
    """待处理目录的扫描结果。"""

    files: list[MediaFile] = field(default_factory=list)
    skipped_small: int = 0
    skipped_nfo_dirs: int = 0

    @property
    def total_size(self) -> int:
        return sum(item.size for item in self.files)


@dataclass
class LibraryStats:
    """媒体库盘点结果。"""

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


def _compile_ignored(patterns: tuple[str, ...], extra: tuple[str, ...]) -> re.Pattern[str]:
    merged = [*patterns, *(re.escape(name) for name in extra if name)]
    return re.compile("|".join(merged)) if merged else re.compile(r"(?!x)x")


def _has_nfo(directory: Path) -> bool:
    try:
        with os.scandir(directory) as entries:
            return any(entry.name.lower().endswith(".nfo") for entry in entries if entry.is_file())
    except OSError:
        return False


def scan_input(
    root: Path,
    *,
    extensions: tuple[str, ...],
    minimum_size: int,
    ignored_patterns: tuple[str, ...] = (),
    skip_nfo_dir: bool = True,
    extra_ignored: tuple[str, ...] = (STAGE_DIRNAME, FAILED_DIRNAME),
) -> InputScan:
    """扫描待整理目录，规则与 JavSP ``scan_movies`` 一致。"""
    result = InputScan()
    ignored = _compile_ignored(ignored_patterns, extra_ignored)
    extensions = tuple(item.lower() for item in extensions)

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
    """解析一个 NFO 中的演员名（``<actor><name>``），按出现顺序去重。"""
    tree = ElementTree.parse(nfo_path)
    names: list[str] = []
    for actor in tree.getroot().iter("actor"):
        name_node = actor.find("name")
        if name_node is None or not name_node.text:
            continue
        name = name_node.text.strip()
        if name and name not in names:
            names.append(name)
    return names


def scan_library(root: Path, *, sample_limit: int = 10) -> LibraryStats:
    """统计媒体库的影片数、演员出现次数，以及缺失/孤立 NFO 的目录。

    只有“同时存在视频与 NFO”的目录才算一部影片；仅剩 NFO 的目录视为已删除影片的残留，
    单独计数，且不参与演员统计（否则会把已删影片的演员算进名单）。
    """
    stats = LibraryStats()
    video_suffixes = {".mp4", ".mkv", ".wmv", ".avi", ".mov", ".ts", ".m2ts", ".iso", ".rmvb", ".strm"}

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
            nfo_path = directory / nfo_name
            try:
                actresses = parse_nfo_actresses(nfo_path)
            except (ElementTree.ParseError, OSError):
                stats.bad_nfo += 1
                continue
            stats.films += 1
            for name in actresses:
                stats.actresses[name] = stats.actresses.get(name, 0) + 1
    return stats


def human_size(value: int) -> str:
    """把字节数格式化为易读文本。"""
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"
