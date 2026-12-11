"""数据模型：影片信息与番号。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class VideoId:
    """从文件名识别出的番号。"""

    num: str
    raw: str = ""
    kind: str = "dvd"  # dvd | fc2 | cid
    #: 已知的演员（修库时用来在“同番号多个作品”里挑对的那一个）
    actresses: tuple[str, ...] = ()
    #: 影片加入时间（文件创建时间，时间戳），用来挑“日期最接近”的同番号作品
    added_at: float = 0.0

    def __str__(self) -> str:
        return self.num


@dataclass
class Movie:
    """合并后的影片信息（字段可来自不同站点）。"""

    num: str
    title: str = ""
    original_title: str = ""
    plot: str = ""
    cover_url: str = ""
    fanart_url: str = ""
    actresses: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    release_date: str = ""
    duration: int = 0
    maker: str = ""
    series: str = ""
    rating: float = 0.0
    sources: dict[str, str] = field(default_factory=dict)

    def merge(self, other: "Movie") -> None:
        """用另一份数据补齐缺失字段（不覆盖已有值）。"""
        for name in ("title", "original_title", "plot", "cover_url", "fanart_url",
                     "release_date", "maker", "series"):
            if not getattr(self, name) and getattr(other, name):
                setattr(self, name, getattr(other, name))
        if not self.duration and other.duration:
            self.duration = other.duration
        if not self.rating and other.rating:
            self.rating = other.rating
        if not self.actresses and other.actresses:
            self.actresses = list(other.actresses)
        if not self.genres and other.genres:
            self.genres = list(other.genres)
        for key, value in other.sources.items():
            self.sources.setdefault(key, value)

    @property
    def complete(self) -> bool:
        return bool(self.title and self.cover_url)
