"""Emby 客户端：媒体库刷新、扫描等待与人员头像状态查询。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

_TASK_KEY = "RefreshLibrary"
_PAGE_SIZE = 200


class EmbyError(RuntimeError):
    """Emby 不可达或返回异常。"""


@dataclass(frozen=True)
class Person:
    """媒体库中的演员/人员。"""

    id: str
    name: str
    has_image: bool


@dataclass(frozen=True)
class Library:
    """匹配到的媒体库。"""

    id: str
    name: str
    paths: tuple[str, ...]


class EmbyClient:
    """极简 Emby REST 客户端（只依赖标准库）。"""

    def __init__(self, host: str, api_key: str, *, timeout: float = 20.0) -> None:
        self.host = host if host.endswith("/") else host + "/"
        self.api_key = api_key
        self.timeout = timeout

    # ------------------------------------------------------------ HTTP

    def _request(
        self,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        method: str = "GET",
        data: bytes | None = None,
        content_type: str = "application/json",
    ) -> object:
        url = urllib.parse.urljoin(self.host, path.lstrip("/"))
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            method=method,
            data=data,
            headers={
                "X-Emby-Token": self.api_key,
                "Accept": "application/json",
                "Content-Type": content_type,
                "User-Agent": "JavFlow",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise EmbyError(f"Emby 返回 HTTP {exc.code}：{url}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise EmbyError(f"无法连接 Emby（{self.host}）：{exc}") from exc
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EmbyError(f"Emby 返回内容无法解析：{url}") from exc

    # ------------------------------------------------------------ 媒体库

    def find_library(self, target: Path) -> Library:
        """按媒体库根目录匹配 Emby 中的库。"""
        folders = self._request("/Library/VirtualFolders")
        if not isinstance(folders, list):
            raise EmbyError("Emby 媒体库列表格式异常")
        target_norm = _norm(target)
        for folder in folders:
            locations = folder.get("Locations") or []
            normalized = [_norm(Path(item)) for item in locations]
            if target_norm in normalized:
                return Library(
                    id=str(folder.get("ItemId") or folder.get("Id") or ""),
                    name=str(folder.get("Name") or ""),
                    paths=tuple(locations),
                )
        available = "、".join(
            f"{folder.get('Name')}（{'，'.join(folder.get('Locations') or [])}）" for folder in folders
        )
        raise EmbyError(f"Emby 中找不到与 {target} 对应的媒体库。现有库：{available}")

    # ------------------------------------------------------------ 刷新

    def _scan_task(self) -> dict:
        tasks = self._request("/ScheduledTasks")
        if not isinstance(tasks, list):
            raise EmbyError("Emby 定时任务列表格式异常")
        for task in tasks:
            if task.get("Key") == _TASK_KEY:
                return task
        raise EmbyError("Emby 中找不到“Scan media library”任务")

    @staticmethod
    def _last_start(task: dict) -> str:
        result = task.get("LastExecutionResult") or {}
        return str(result.get("StartTimeUtc") or "")

    def trigger_refresh(self) -> None:
        """请求扫描全部媒体库（Emby 只提供全局刷新接口）。"""
        self._request("/Library/Refresh", method="POST")

    def wait_refresh(self, *, timeout: int, grace: int, poll: float = 2.0) -> str:
        """等待新一次扫描结束。

        返回 ``completed``（观察到新一轮扫描并结束）、``idle``（宽限期内未触发新扫描）
        或 ``timeout``（超过总超时）。
        """
        before = self._last_start(self._scan_task())
        self.trigger_refresh()
        started = time.monotonic()
        deadline = started + timeout
        while time.monotonic() < deadline:
            task = self._scan_task()
            current = self._last_start(task)
            if current and current != before and task.get("State") == "Idle":
                return "completed"
            elapsed = time.monotonic() - started
            if elapsed >= grace and current == before and task.get("State") == "Idle":
                return "idle"
            time.sleep(poll)
        return "timeout"

    # ------------------------------------------------------------ 人员

    def upload_person_image(self, person_id: str, image: bytes) -> None:
        """按 Gfriends 相同的接口上传演员头像（base64 JPEG 文本作为请求体）。"""
        if not image:
            raise EmbyError("头像文件为空")
        import base64

        self._request(
            f"/Items/{person_id}/Images/Primary",
            method="POST",
            data=base64.b64encode(image),
            content_type="image/jpeg",
        )

    def persons(self, library_id: str | None = None) -> list[Person]:
        """分页拉取人员；按名称去重（同名保留第一次出现的）。"""
        people: list[Person] = []
        seen: set[str] = set()
        start = 0
        while True:
            params: dict[str, str | int] = {
                "Recursive": "true",
                "Limit": _PAGE_SIZE,
                "StartIndex": start,
                "Fields": "ProviderIds",
            }
            if library_id:
                params["ParentId"] = library_id
            payload = self._request("/Persons", params=params)
            if not isinstance(payload, dict):
                raise EmbyError("Emby 人员列表格式异常")
            items = payload.get("Items") or []
            for item in items:
                name = str(item.get("Name") or "").strip()
                person_id = str(item.get("Id") or "")
                if not name or not person_id or name in seen:
                    continue
                seen.add(name)
                people.append(
                    Person(id=person_id, name=name, has_image=bool(item.get("ImageTags")))
                )
            start += len(items)
            total = int(payload.get("TotalRecordCount") or 0)
            if not items or start >= total:
                break
        return people


def _norm(path: Path) -> str:
    try:
        return str(path.resolve()).rstrip("\\/").lower()
    except OSError:
        return str(path).rstrip("\\/").lower()
