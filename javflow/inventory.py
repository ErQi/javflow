"""头像盘点：把本地演员清单、Emby 人员状态与头像来源归并为可执行结论。"""

from __future__ import annotations

from dataclasses import dataclass, field

from .emby import Person
from .gfriends import GfriendsIndex

STATUS_ORDER = ("imported", "local", "cached", "repo", "unmatched", "none")

STATUS_LABELS = {
    "imported": "已导入",
    "local": "本地待导入",
    "cached": "缓存待导入",
    "repo": "仓库可下载",
    "unmatched": "Emby 无此人",
    "none": "无来源",
}

#: 需要执行头像补全的状态（不是“已导入”，也不是“完全没来源”）
ACTIONABLE = ("local", "cached", "repo")


@dataclass(frozen=True)
class ActressEntry:
    """一位演员的头像状态。"""

    name: str
    movies: int
    status: str
    person_id: str | None = None

    @property
    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)


@dataclass
class Inventory:
    """整库头像盘点结果。"""

    entries: list[ActressEntry] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    repository_available: bool = False

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def with_avatar(self) -> int:
        return self.counts.get("imported", 0)

    @property
    def actionable(self) -> list[ActressEntry]:
        return [entry for entry in self.entries if entry.status in ACTIONABLE]

    @property
    def missing(self) -> list[ActressEntry]:
        return [entry for entry in self.entries if entry.status == "none"]

    def summary(self) -> str:
        parts = [f"{STATUS_LABELS[key]}{self.counts.get(key, 0)}" for key in STATUS_ORDER]
        return "，".join(parts)


def build_inventory(
    actresses: dict[str, int],
    persons: list[Person] | None,
    index: GfriendsIndex,
) -> Inventory:
    """按“已导入 > 未匹配 > 本地 > 缓存 > 仓库 > 无来源”的顺序归类。

    Emby 中没有对应人员时无法上传头像，一律标为 ``unmatched``；
    Emby 不可用（``persons is None``）时退化为纯本地来源判断。
    """
    by_name = {person.name.strip(): person for person in persons or []}
    emby_available = persons is not None
    entries: list[ActressEntry] = []

    for name, movies in actresses.items():
        person = by_name.get(name.strip())
        if person is not None and person.has_image:
            status = "imported"
        elif emby_available and person is None:
            status = "unmatched"
        elif index.has_local_avatar(name):
            status = "local"
        elif index.has_cached(name):
            status = "cached"
        elif index.repo_has(name):
            status = "repo"
        else:
            status = "none"
        entries.append(
            ActressEntry(
                name=name,
                movies=movies,
                status=status,
                person_id=person.id if person else None,
            )
        )

    entries.sort(key=lambda item: (STATUS_ORDER.index(item.status), -item.movies, item.name))
    counts = {key: 0 for key in STATUS_ORDER}
    for entry in entries:
        counts[entry.status] += 1
    return Inventory(entries=entries, counts=counts, repository_available=index.has_repo_tree)
