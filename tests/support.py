"""测试共用的最小环境构造。"""

from __future__ import annotations

import logging
from pathlib import Path

from javflow.config import EmbySettings, GfriendsApp, JavSpApp, Settings


DEFAULT_RAW_CONFIG = """\
scanner:
  input_directory:  G:\\待处理
  ignored_folder_name_pattern: ['^\\.', '^#recycle$']
  manual: yes
summarizer:
  move_files: true
other:
  interactive: true
  check_update: true
  auto_update: true
"""


def make_settings(
    root: Path,
    *,
    steps: tuple[str, ...] = ("files",),
    dry_run: bool = True,
    move_files: bool = True,
    timeout: int = 60,
) -> Settings:
    input_dir = root / "待处理"
    library_dir = root / "小电影"
    input_dir.mkdir(parents=True, exist_ok=True)
    library_dir.mkdir(parents=True, exist_ok=True)
    javsp = JavSpApp(
        exe=root / "JavSP.exe",
        workdir=root,
        config_path=root / "config.yml",
        timeout=timeout,
        move_files=move_files,
        input_dir=input_dir,
        library_dir=library_dir,
        minimum_size=1,
        extensions=(".mp4", ".mkv"),
        ignored_patterns=(),
        skip_nfo_dir=True,
        raw_config=DEFAULT_RAW_CONFIG,
    )
    gfriends = GfriendsApp(
        exe=root / "Gfriends Inputer.exe",
        home=root,
        config_path=root / "config.ini",
        timeout=timeout,
    )
    emby = EmbySettings(
        host="http://127.0.0.1:8096/",
        api_key="k",
        library_name="",
        refresh_timeout=5,
        refresh_grace=1,
    )
    return Settings(
        base_dir=root,
        log_dir=root / "logs",
        steps=steps,
        dry_run=dry_run,
        javsp=javsp,
        gfriends=gfriends,
        emby=emby,
    )


def quiet_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(f"javflow.test.{name}")
    logger.setLevel(logging.CRITICAL)
    logger.handlers = [logging.NullHandler()]
    return logger


def write_video(path: Path, size: int = 32) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * size)
    return path


def write_nfo(path: Path, actresses: list[str], title: str = "T") -> Path:
    actors = "\n".join(f"<actor><name>{name}</name></actor>" for name in actresses)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<movie><title>{title}</title>{actors}</movie>", encoding="utf-8")
    return path
