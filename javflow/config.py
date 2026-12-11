"""配置：单一 config.toml，自包含刮削、翻译与头像能力。"""

from __future__ import annotations

import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

#: 流水线阶段（按执行顺序）
DEFAULT_STEPS: tuple[str, ...] = ("files", "scrape", "refresh", "avatars")
#: 全部可用阶段（localize 为存量库汉化、tidy 为存量库整理、polish 为简介与标题润色，默认不参与全流程）
STEPS: tuple[str, ...] = (*DEFAULT_STEPS, "localize", "tidy", "polish")


class ConfigError(RuntimeError):
    """配置不满足要求（退出码 2）。"""


@dataclass(frozen=True)
class NetworkSettings:
    proxy: str = ""
    timeout: float = 20.0
    retries: int = 2
    interval: float = 1.2


@dataclass(frozen=True)
class ScraperSettings:
    sites: tuple[str, ...] = ("javdb", "jav321", "fanza")
    min_size_bytes: int = 100 * 1024 * 1024


@dataclass(frozen=True)
class TranslateSettings:
    engine: str = "google"
    target: str = "zh-CN"
    openai_url: str = ""
    openai_api_key: str = ""
    openai_model: str = ""
    interval: float = 0.4
    workers: int = 3
    local_url: str = ""
    local_model: str = ""


@dataclass(frozen=True)
class OrganizeSettings:
    folder_pattern: str = "{actress}\\[{num}] {title}"
    max_title: int = 80
    crop_bias: float = 0.45


@dataclass(frozen=True)
class EmbySettings:
    host: str = ""
    api_key: str = ""
    refresh_timeout: int = 300
    refresh_grace: int = 30


@dataclass(frozen=True)
class AvatarSettings:
    local_dir: Path = Path("Avatar")
    cache_dir: Path = Path(".cache/avatars")
    repository: str = "https://raw.githubusercontent.com/gfriends/gfriends/master/"
    prefer_ai: bool = False


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    input_dir: Path
    library_dir: Path
    log_dir: Path
    steps: tuple[str, ...]
    dry_run: bool
    network: NetworkSettings
    scraper: ScraperSettings
    translate: TranslateSettings
    organize: OrganizeSettings
    emby: EmbySettings
    avatars: AvatarSettings


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _table(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def _resolve(base: Path, value: str | None, default: str) -> Path:
    raw = (value or default).strip()
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def _parse_steps(raw: object, default: tuple[str, ...]) -> tuple[str, ...]:
    if not raw:
        return default
    if isinstance(raw, (list, tuple)):
        items = [str(item).strip().lower() for item in raw if str(item).strip()]
    else:
        items = [item.strip().lower() for item in str(raw).split(",") if item.strip()]
    unknown = [item for item in items if item not in STEPS]
    if unknown:
        raise ConfigError(f"未知阶段：{', '.join(unknown)}（可选：{', '.join(STEPS)}）")
    return tuple(dict.fromkeys(items)) or default


def load_settings(
    *,
    config_path: Path | None = None,
    base_dir: Path | None = None,
    steps: str | None = None,
    dry_run: bool = False,
) -> Settings:
    base = (base_dir or app_base_dir()).resolve()
    if config_path is None:
        candidates = [base / "config.toml", base.parent / "config.toml"]
        config_path = next((path for path in candidates if path.is_file()), candidates[0])
    if not config_path.is_file():
        raise ConfigError(
            f"缺少配置文件：{config_path}\n"
            "请复制 config.example.toml 为 config.toml，填写待处理目录、媒体库目录、代理与 Emby 信息。"
        )
    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"无法读取配置 {config_path}：{exc}") from exc
    config_base = config_path.parent

    paths = _table(data, "paths")
    if not paths.get("input_dir"):
        raise ConfigError("缺少 paths.input_dir（待处理目录）")
    input_dir = _resolve(config_base, paths.get("input_dir"), "")
    if not input_dir.is_dir():
        raise ConfigError(f"待处理目录不存在：{input_dir}")

    library_setting = paths.get("library_dir")
    if not library_setting:
        raise ConfigError("缺少 paths.library_dir（影片整理到的媒体库根目录）")
    library_dir = _resolve(config_base, library_setting, "")
    library_dir.mkdir(parents=True, exist_ok=True)

    network_table = _table(data, "network")
    network = NetworkSettings(
        proxy=str(network_table.get("proxy") or "").strip(),
        timeout=float(network_table.get("timeout", 20)),
        retries=int(network_table.get("retries", 2)),
        interval=float(network_table.get("interval", 1.2)),
    )

    scraper_table = _table(data, "scraper")
    sites = scraper_table.get("sites") or ["javdb", "jav321", "fanza"]
    scraper = ScraperSettings(
        sites=tuple(str(site).lower() for site in sites),
        min_size_bytes=int(float(scraper_table.get("min_size_mb", 100)) * 1024 * 1024),
    )

    translate_table = _table(data, "translate")
    translate = TranslateSettings(
        engine=str(translate_table.get("engine") or "google").lower(),
        target=str(translate_table.get("target") or "zh-CN"),
        openai_url=str(translate_table.get("openai_url") or ""),
        openai_api_key=str(translate_table.get("openai_api_key") or ""),
        openai_model=str(translate_table.get("openai_model") or ""),
        interval=float(translate_table.get("interval", 0.4)),
        workers=max(1, int(translate_table.get("workers", 3))),
        local_url=str(translate_table.get("local_url") or "").strip(),
        local_model=str(translate_table.get("local_model") or "").strip(),
    )

    organize_table = _table(data, "organize")
    organize = OrganizeSettings(
        folder_pattern=str(organize_table.get("folder_pattern") or "{actress}\\[{num}] {title}"),
        max_title=int(organize_table.get("max_title", 80)),
        crop_bias=float(organize_table.get("crop_bias", 0.45)),
    )

    emby_table = _table(data, "emby")
    emby = EmbySettings(
        host=str(emby_table.get("host") or "").strip(),
        api_key=str(emby_table.get("api_key") or "").strip(),
        refresh_timeout=int(emby_table.get("refresh_timeout", 300)),
        refresh_grace=int(emby_table.get("refresh_grace", 30)),
    )

    pipeline_table = _table(data, "pipeline")
    log_dir = _resolve(config_base, pipeline_table.get("log_dir"), "logs")
    steps_value = steps if steps is not None else pipeline_table.get("steps")
    parsed_steps = _parse_steps(steps_value, DEFAULT_STEPS)
    if ("refresh" in parsed_steps or "avatars" in parsed_steps) and (
        not emby.host or not emby.api_key
    ):
        raise ConfigError("refresh/avatars 阶段需要 emby.host 与 emby.api_key")

    avatar_table = _table(data, "avatars")
    avatars = AvatarSettings(
        local_dir=_resolve(config_base, avatar_table.get("local_dir"), "Avatar"),
        cache_dir=_resolve(config_base, avatar_table.get("cache_dir"), ".cache/avatars"),
        repository=str(
            avatar_table.get("repository")
            or "https://raw.githubusercontent.com/gfriends/gfriends/master/"
        ),
        prefer_ai=bool(avatar_table.get("prefer_ai", False)),
    )

    pipeline_table = _table(data, "pipeline")
    log_dir = _resolve(config_base, pipeline_table.get("log_dir"), "logs")

    return Settings(
        base_dir=base,
        input_dir=input_dir,
        library_dir=library_dir,
        log_dir=log_dir,
        steps=parsed_steps,
        dry_run=dry_run,
        network=network,
        scraper=scraper,
        translate=translate,
        organize=organize,
        emby=emby,
        avatars=avatars,
    )
