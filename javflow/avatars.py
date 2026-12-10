"""演员头像：本地优先、仓库下载、2:3 裁剪与缓存。"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from .http import HttpClient
from .images import ImageError, crop_to_ratio, encode_jpeg, open_image
from .organize import safe_component

logger = logging.getLogger("javflow.avatars")

_TREE_CACHE_SECONDS = 7 * 24 * 3600
_IMAGE_SUFFIX = re.compile(r"-\d+$")


@dataclass
class AvatarHit:
    """头像来源。"""

    data: bytes
    path: Path | None
    source: str  # local | cache | repo


class AvatarStore:
    """维护本地头像、下载缓存与 Gfriends 仓库索引。"""

    def __init__(
        self,
        *,
        local_dir: Path,
        cache_dir: Path,
        repository: str = "https://raw.githubusercontent.com/gfriends/gfriends/master/",
        prefer_ai: bool = False,
    ) -> None:
        self.local_dir = local_dir
        self.cache_dir = cache_dir
        self.repository = repository if repository.endswith("/") else repository + "/"
        self.prefer_ai = prefer_ai
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._local: dict[str, Path] | None = None
        self._cached: dict[str, Path] | None = None
        self._repo: dict[str, str] | None = None

    # ------------------------------------------------------------ 索引

    def _scan(self, directory: Path) -> dict[str, Path]:
        result: dict[str, Path] = {}
        if not directory.is_dir():
            return result
        for path in sorted(directory.rglob("*.jpg")):
            if path.is_file():
                result.setdefault(_IMAGE_SUFFIX.sub("", path.stem), path)
        return result

    def local_paths(self) -> dict[str, Path]:
        if self._local is None:
            self._local = self._scan(self.local_dir)
        return self._local

    def cached_paths(self) -> dict[str, Path]:
        if self._cached is None:
            self._cached = self._scan(self.cache_dir)
        return self._cached

    def find_file(self, name: str) -> tuple[Path, str] | None:
        for source, paths in (("local", self.local_paths()), ("cache", self.cached_paths())):
            if name in paths:
                return paths[name], source
            stripped = _strip_brackets(name)
            if stripped and stripped in paths:
                return paths[stripped], source
        return None

    # ------------------------------------------------------------ 仓库

    @property
    def tree_path(self) -> Path:
        return self.cache_dir / "Filetree.json"

    def repo_map(self, client: HttpClient | None = None) -> dict[str, str]:
        """名字 → 下载地址；优先使用本地缓存，过期后尝试更新。"""
        if self._repo is not None:
            return self._repo
        if self.tree_path.is_file() and time.time() - self.tree_path.stat().st_mtime < _TREE_CACHE_SECONDS:
            self._repo = self._load_tree(self.tree_path)
            return self._repo
        if client is None:
            self._repo = self._load_tree(self.tree_path) if self.tree_path.is_file() else {}
            return self._repo
        try:
            data = client.get_bytes(self.repository + "Filetree.json")
            self.tree_path.write_bytes(data)
            self._repo = self._load_tree_bytes(data)
        except Exception as exc:  # noqa: BLE001 - 仓库不可用时退回本地缓存
            logger.warning("更新头像仓库索引失败：%s", exc)
            self._repo = self._load_tree(self.tree_path) if self.tree_path.is_file() else {}
        return self._repo

    def _load_tree(self, path: Path) -> dict[str, str]:
        try:
            return self._load_tree_bytes(path.read_bytes())
        except (OSError, ValueError):
            logger.warning("头像仓库索引损坏：%s", path)
            return {}

    def _load_tree_bytes(self, data: bytes) -> dict[str, str]:
        payload = json.loads(data.decode("utf-8"))
        mapping: dict[str, str] = {}
        for group, files in (payload.get("Content") or {}).items():
            for filename in files:
                key = str(filename)
                if not key.lower().endswith(".jpg"):
                    continue
                value = str(files[filename])
                display = key[:-4]
                if self.prefer_ai:
                    url = self.repository + f"Content/{group}/{value}"
                else:
                    display = display.replace("AI-Fix-", "")
                    url = self.repository + f"Content/{group}/{value.replace('AI-Fix-', '')}"
                mapping.setdefault(display, urllib.parse.quote(url, safe=":/?&=%#"))
        return mapping

    def repo_url(self, name: str, client: HttpClient | None = None) -> str | None:
        mapping = self.repo_map(client)
        if name in mapping:
            return mapping[name]
        stripped = _strip_brackets(name)
        return mapping.get(stripped) if stripped else None

    # ------------------------------------------------------------ 取用

    def ensure_avatar(self, client: HttpClient, name: str) -> AvatarHit | None:
        """本地 → 缓存 → 仓库，返回已裁剪的 JPEG 数据。"""
        found = self.find_file(name)
        if found is not None:
            path, source = found
            try:
                data = encode_jpeg(crop_to_ratio(open_image(path.read_bytes()), 2 / 3), 92)
                return AvatarHit(data=data, path=path, source=source)
            except (OSError, ImageError) as exc:
                logger.warning("本地头像不可用 %s：%s", path, exc)

        url = self.repo_url(name, client)
        if not url:
            return None
        try:
            raw = client.get_bytes(url)
            image = crop_to_ratio(open_image(raw), 2 / 3)
            data = encode_jpeg(image, 92)
        except Exception as exc:  # noqa: BLE001 - 单张下载失败不中断整体
            logger.warning("下载头像失败 %s：%s", name, exc)
            return None
        cache_path = self.cache_dir / f"{safe_component(name, 80)}.jpg"
        try:
            cache_path.write_bytes(data)
            self.cached_paths()[name] = cache_path
        except OSError as exc:
            logger.warning("写入头像缓存失败 %s：%s", cache_path, exc)
        return AvatarHit(data=data, path=cache_path, source="repo")


def _strip_brackets(name: str) -> str:
    stripped = re.sub(r"（.*?）", "", name)
    return re.sub(r"\(.*?\)", "", stripped).strip()
