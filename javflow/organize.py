"""整理归档：命名、NFO、封面与文件移动。"""

from __future__ import annotations

import re
import shutil
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .images import crop_to_ratio, encode_jpeg, open_image
from .models import Movie

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def strip_actress_suffix(text: str, actresses: list[str]) -> str:
    """去掉标题末尾拼着的演员名（JavDB/JAV321 常见）。"""
    result = (text or "").strip()
    changed = True
    while changed:
        changed = False
        for name in actresses:
            if name and result.endswith(name):
                result = result[: -len(name)].rstrip(" 　-、,。")
                changed = True
    return result


def safe_component(text: str, limit: int = 80) -> str:
    """把字符串变成合法的路径片段。"""
    cleaned = _ILLEGAL.sub("_", (text or "").strip())
    cleaned = cleaned.replace("\n", " ").strip(" .")
    if len(cleaned) > limit:
        cleaned = cleaned[:limit].rstrip(" .")
    return cleaned or "未知"


def format_fields(movie: Movie, *, max_title: int = 80) -> dict[str, str]:
    actresses = ",".join(movie.actresses) if movie.actresses else "未知演员"
    return {
        "num": safe_component(movie.num, 24),
        "title": safe_component(movie.title, max_title),
        "original_title": safe_component(movie.original_title, max_title),
        "actress": safe_component(actresses, 120),
        "maker": safe_component(movie.maker, 40),
        "series": safe_component(movie.series, 60),
        "date": safe_component(movie.release_date, 10),
        "year": safe_component(movie.release_date[:4], 4),
    }


def target_dir(movie: Movie, library: Path, pattern: str, *, max_title: int = 80) -> Path:
    fields = format_fields(movie, max_title=max_title)
    relative = pattern.format(**fields)
    return library / relative


def write_nfo(movie: Movie, path: Path, *, translated: bool = True) -> None:
    root = ET.Element("movie")
    ET.SubElement(root, "title").text = f"{movie.num} {movie.title}".strip()
    if movie.original_title:
        ET.SubElement(root, "originaltitle").text = movie.original_title
    if movie.plot:
        ET.SubElement(root, "plot").text = movie.plot
    if movie.duration:
        ET.SubElement(root, "runtime").text = str(movie.duration)
    ET.SubElement(root, "mpaa").text = "NC-17"
    ET.SubElement(root, "uniqueid", type="num", default="true").text = movie.num
    for genre in movie.genres:
        ET.SubElement(root, "genre").text = genre
    if movie.release_date:
        ET.SubElement(root, "premiered").text = movie.release_date
    if movie.maker:
        ET.SubElement(root, "studio").text = movie.maker
    if movie.series:
        ET.SubElement(root, "set").append(_text("name", movie.series))
    if movie.rating:
        ET.SubElement(root, "rating").text = f"{movie.rating:.1f}"
    for actress in movie.actresses:
        actor = ET.SubElement(root, "actor")
        ET.SubElement(actor, "name").text = actress
    ET.indent(root, space="  ")
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def _text(tag: str, value: str) -> ET.Element:
    element = ET.Element(tag)
    element.text = value
    return element


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 1000):
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate
    return path


def move_video(source: Path, dest_dir: Path, num: str) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    destination = unique_path(dest_dir / f"{safe_component(num, 24)}{source.suffix.lower()}")
    shutil.move(str(source), str(destination))
    return destination


def save_images(cover: bytes, dest_dir: Path, *, crop_bias: float = 0.45) -> tuple[Path, Path]:
    """保存 fanart.jpg（原图）与 poster.jpg（2:3 裁剪）。"""
    dest_dir.mkdir(parents=True, exist_ok=True)
    image = open_image(cover)
    fanart = dest_dir / "fanart.jpg"
    fanart.write_bytes(encode_jpeg(image, 92))
    poster = dest_dir / "poster.jpg"
    poster.write_bytes(encode_jpeg(crop_to_ratio(image, 2 / 3, bias=crop_bias), 92))
    return fanart, poster


def stamp(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()
