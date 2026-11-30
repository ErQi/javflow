"""Gfriends Inputer 集成：本地头像索引、调用与结果解析。"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import Settings
from .progress import LiveStatus
from .runner import RunResult, run_command

_IMAGE_SUFFIX = re.compile(r"-\d+$")
_IMPORTED_PATTERN = re.compile(r"本次导入/更新头像\s*(\d+)\s*枚")
_PERSONS_PATTERN = re.compile(r"演职人员共\s*(\d+)\s*人，其中\s*(\d+)\s*人之前已有头像")
_ACTIVE_PATTERN = re.compile(r"(正在下载|正在优化|正在导入|搜索信息)[:：]\s*(.+)")

#: 上游阶段标记 → 控制台文案
_STAGE_MARKERS = (
    ("连接 Emby", "连接 Emby…"),
    ("连接 Gfriends", "连接头像仓库…"),
    ("引擎初始化", "初始化…"),
    ("下载头像", "下载头像…"),
    ("优化头像尺寸", "尺寸优化…"),
    ("导入头像", "导入头像…"),
    ("下载完成", "下载完成"),
    ("导入完成", "导入完成"),
)


def progress_text(segment: str) -> str | None:
    """把 Gfriends 的一条输出映射为控制台进度文案（返回 None 表示忽略）。"""
    match = _ACTIVE_PATTERN.search(segment)
    if match:
        return f"{match.group(1)}：{match.group(2).strip()}"[:80]
    for marker, label in _STAGE_MARKERS:
        if marker in segment:
            return label
    return None


def _update_status(status: LiveStatus, text: str) -> None:
    mapped = progress_text(text)
    if mapped:
        status.update(mapped)


@dataclass
class GfriendsIndex:
    """本地头像三来源索引：``Avatar/``、``image/`` 缓存与仓库 ``Filetree.json``。"""

    home: Path

    def __post_init__(self) -> None:
        self.avatar_dir = self.home / "Avatar"
        self.image_dir = self.home / "image"
        self.filetree_path = self.home / "Getter" / "Filetree.json"
        self._local_paths: dict[str, Path] | None = None
        self._cached_paths: dict[str, Path] | None = None
        self._repo_names: set[str] | None = None

    # ------------------------------------------------------------ 本地

    @property
    def has_repo_tree(self) -> bool:
        return self.filetree_path.is_file()

    @staticmethod
    def _scan_jpgs(directory: Path) -> dict[str, Path]:
        paths: dict[str, Path] = {}
        if not directory.is_dir():
            return paths
        for path in sorted(directory.rglob("*.jpg")):
            if not path.is_file():
                continue
            name = _IMAGE_SUFFIX.sub("", path.stem)
            paths.setdefault(name, path)
        return paths

    def local_paths(self) -> dict[str, Path]:
        """``Avatar/`` 中自定义头像的 名字 → 文件（Gfriends 会递归遍历该目录）。"""
        if self._local_paths is None:
            self._local_paths = self._scan_jpgs(self.avatar_dir)
        return self._local_paths

    def cached_paths(self) -> dict[str, Path]:
        """``image/`` 中已下载头像的 名字 → 文件（多头像文件名形如 ``名字-1.jpg``）。"""
        if self._cached_paths is None:
            self._cached_paths = self._scan_jpgs(self.image_dir)
        return self._cached_paths

    def local_names(self) -> set[str]:
        return set(self.local_paths())

    def cached_names(self) -> set[str]:
        return set(self.cached_paths())

    def has_local_avatar(self, name: str) -> bool:
        return name in self.local_paths()

    def has_cached(self, name: str) -> bool:
        return name in self.cached_paths()

    def find_local_file(self, name: str) -> Path | None:
        """优先返回 ``Avatar/`` 中的文件，其次 ``image/`` 缓存。"""
        for paths in (self.local_paths(), self.cached_paths()):
            if name in paths:
                return paths[name]
            stripped = self._strip_brackets(name)
            if stripped and stripped in paths:
                return paths[stripped]
        return None

    # ------------------------------------------------------------ 仓库

    def repo_names(self) -> set[str]:
        """仓库文件树中的演员名（去掉 ``.jpg`` 与 ``AI-Fix-`` 前缀）。"""
        if self._repo_names is not None:
            return self._repo_names
        names: set[str] = set()
        if self.filetree_path.is_file():
            try:
                payload = json.loads(self.filetree_path.read_text(encoding="utf-8"))
                content = payload.get("Content") or {}
                for group in content.values():
                    for filename in group:
                        stem = str(filename)
                        if stem.lower().endswith(".jpg"):
                            stem = stem[:-4]
                        names.add(stem.replace("AI-Fix-", ""))
            except (OSError, ValueError, AttributeError):
                names = set()
        self._repo_names = names
        return names

    @staticmethod
    def _strip_brackets(name: str) -> str:
        stripped = re.sub(r"（.*）", "", name)
        return re.sub(r"\(.*\)", "", stripped).strip()

    def repo_has(self, name: str) -> bool:
        """与上游一致：先精确匹配，再退回去掉括号后的名字。"""
        names = self.repo_names()
        if name in names:
            return True
        stripped = self._strip_brackets(name)
        return bool(stripped) and stripped in names

    @property
    def repo_count(self) -> int:
        return len(self.repo_names())


# ---------------------------------------------------------------- 执行


@dataclass
class GfriendsReport:
    """一次头像补全的结果。"""

    executed: bool = False
    skipped: str = ""
    exit_code: int = 0
    timed_out: bool = False
    imported: int = 0
    persons_total: int = 0
    persons_with_image_before: int = 0
    persons_with_image_after: int = 0
    duration: float = 0.0

    @property
    def added(self) -> int:
        return max(0, self.persons_with_image_after - self.persons_with_image_before)


Runner = Callable[..., RunResult]


def preflight(settings: Settings) -> str:
    """检查无人值守运行的前置条件，返回空字符串表示可用。"""
    home = settings.gfriends.home
    config_path = home / "config.ini"
    if not config_path.is_file():
        return f"缺少 {config_path}"
    missing = [name for name in ("opencv_face_detector_uint8.pb", "opencv_face_detector.pbtxt") if not (home / "Lib" / name).is_file()]
    if missing:
        return f"缺少 Lib 目录下的人脸检测模型：{', '.join(missing)}（缺失时上游会等待按键）"
    return ""


def parse_summary(output: str) -> dict[str, int]:
    """从上游 stdout 解析“本次导入/更新头像 N 枚”等统计。"""
    result: dict[str, int] = {}
    imported = _IMPORTED_PATTERN.search(output)
    if imported:
        result["imported"] = int(imported.group(1))
    persons = _PERSONS_PATTERN.search(output)
    if persons:
        result["persons"] = int(persons.group(1))
        result["before_with_image"] = int(persons.group(2))
    return result


def run_inputer(settings: Settings, logger: logging.Logger, *, runner: Runner = run_command) -> GfriendsReport:
    """以静默模式运行 Gfriends Inputer，并解析其输出统计。

    上游的退出码几乎恒为 0，因此结果以 Emby 头像数量差与日志文本互相印证。
    """
    started = time.monotonic()
    report = GfriendsReport()
    reason = preflight(settings)
    if reason:
        report.skipped = reason
        report.duration = time.monotonic() - started
        return report

    # 固定读取自身目录下的 config.ini，因此必须以该目录为 cwd；-q 抑制交互，
    # --skip-update 跳过联网自更新，stdin 由 runner 接到 NUL。
    status = LiveStatus("Gfriends")
    try:
        result = runner(
            [str(settings.gfriends.exe), "-q", "--skip-update"],
            cwd=settings.gfriends.home,
            timeout=settings.gfriends.timeout,
            log=logger,
            on_segment=lambda text: _update_status(status, text),
        )
    finally:
        status.close()
    report.executed = True
    report.exit_code = result.code
    report.timed_out = result.timed_out
    report.duration = time.monotonic() - started
    summary = parse_summary(result.output)
    report.imported = summary.get("imported", 0)
    report.persons_total = summary.get("persons", 0)
    logger.info(
        "Gfriends 结束：退出码=%s，导入=%s，耗时=%.1fs", result.code, report.imported, report.duration
    )
    return report
