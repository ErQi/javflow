"""测试共用：配置与假客户端。"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from javflow.config import Settings, load_settings
from javflow.http import Response


def quiet_logger(name: str = "test") -> logging.Logger:
    logger = logging.getLogger(f"javflow.test.{name}")
    logger.setLevel(logging.CRITICAL)
    logger.handlers = [logging.NullHandler()]
    return logger


def make_settings(root: Path) -> Settings:
    """构造一份指向临时目录的配置。"""
    input_dir = root / "待处理"
    library_dir = root / "小电影"
    input_dir.mkdir(parents=True, exist_ok=True)
    library_dir.mkdir(parents=True, exist_ok=True)
    (root / "config.toml").write_text(
        "[paths]\n"
        f"input_dir = '{input_dir}'\n"
        f"library_dir = '{library_dir}'\n"
        "[network]\nproxy = ''\n"
        "[emby]\nhost = 'http://127.0.0.1:8096/'\napi_key = 'k'\n",
        encoding="utf-8",
    )
    settings = load_settings(base_dir=root)
    return replace(
        settings,
        log_dir=root / "logs",
        avatars=replace(settings.avatars, local_dir=root / "Avatar", cache_dir=root / ".cache"),
    )


def html_response(html: str, url: str = "https://example.test/") -> Response:
    return Response(url=url, status=200, content=html.encode("utf-8"), headers={})


def json_response(payload: str, url: str = "https://example.test/") -> Response:
    return Response(url=url, status=200, content=payload.encode("utf-8"), headers={})
