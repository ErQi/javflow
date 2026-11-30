"""Gfriends Inputer 集成：本地头像索引、调用与日志解析。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

_IMAGE_SUFFIX = re.compile(r"-\d+$")


@dataclass
class GfriendsIndex:
    """本地头像三来源索引：``Avatar/``、``image/`` 缓存与仓库 ``Filetree.json``。"""

    home: Path

    def __post_init__(self) -> None:
        self.avatar_dir = self.home / "Avatar"
        self.image_dir = self.home / "image"
        self.filetree_path = self.home / "Getter" / "Filetree.json"
        self._local_names: set[str] | None = None
        self._cached_names: set[str] | None = None
        self._repo_names: set[str] | None = None

    # ------------------------------------------------------------ 本地

    @property
    def has_repo_tree(self) -> bool:
        return self.filetree_path.is_file()

    def _scan_jpgs(self, directory: Path) -> set[str]:
        names: set[str] = set()
        if not directory.is_dir():
            return names
        for path in directory.rglob("*.jpg"):
            if path.is_file():
                names.add(_IMAGE_SUFFIX.sub("", path.stem))
        return names

    def local_names(self) -> set[str]:
        """``Avatar/`` 中自定义头像的名字（Gfriends 会递归遍历该目录）。"""
        if self._local_names is None:
            self._local_names = self._scan_jpgs(self.avatar_dir)
        return self._local_names

    def cached_names(self) -> set[str]:
        """``image/`` 中已下载头像的名字（多头像文件名形如 ``名字-1.jpg``）。"""
        if self._cached_names is None:
            self._cached_names = self._scan_jpgs(self.image_dir)
        return self._cached_names

    def has_local_avatar(self, name: str) -> bool:
        return name in self.local_names()

    def has_cached(self, name: str) -> bool:
        return name in self.cached_names()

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
