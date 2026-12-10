"""头像盘点：把演员清单、Emby 状态与本地头像来源归并。"""

from __future__ import annotations

from dataclasses import dataclass, field

from .avatars import AvatarStore
from .emby import Person

STATUS_ORDER = ("imported", "local", "cached", "repo", "unmatched", "none")

STATUS_LABELS = {
    "imported": "已导入",
    "local": "本地待导入",
    "cached": "缓存待导入",
    "repo": "仓库可下载",
    "unmatched": "Emby 无此人",
    "none": "无来源",
}

ACTIONABLE = ("local", "cached", "repo")


@dataclass(frozen=True)
class ActressEntry:
    name: str
    movies: int
    status: str
    person_id: str | None = None

    @property
    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)


@dataclass
class Inventory:
    entries: list[ActressEntry] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def actionable(self) -> list[ActressEntry]:
        return [entry for entry in self.entries if entry.status in ACTIONABLE]

    @property
    def missing(self) -> list[ActressEntry]:
        return [entry for entry in self.entries if entry.status == "none"]

    def summary(self) -> str:
        return "，".join(f"{STATUS_LABELS[key]}{self.counts.get(key, 0)}" for key in STATUS_ORDER)


def build_inventory(
    actresses: dict[str, int],
    persons: list[Person] | None,
    store: AvatarStore,
) -> Inventory:
    """按“已导入 > 未匹配 > 本地 > 缓存 > 仓库 > 无来源”的顺序归类。"""
    by_name = {person.name.strip(): person for person in persons or []}
    emby_available = persons is not None
    entries: list[ActressEntry] = []

    for name, movies in actresses.items():
        person = by_name.get(name.strip())
        if person is not None and person.has_image:
            status = "imported"
        elif emby_available and person is None:
            status = "unmatched"
        elif store.find_file(name) is not None:
            status = "local" if store.find_file(name)[1] == "local" else "cached"
        elif store.repo_url(name):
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
    return Inventory(entries=entries, counts=counts)
