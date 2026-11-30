"""配置加载：自动发现上游程序与配置，并允许 config.toml 覆盖。

javflow 默认不要求用户填写任何路径：在项目根目录（打包后为 exe 所在目录）
及上两级目录中查找 JavSP 与 Gfriends Inputer 的安装目录，再从它们各自的
配置文件里读取待处理目录、媒体库目录与 Emby 连接信息。
"""

from __future__ import annotations

import configparser
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

#: 流水线阶段（按执行顺序）
STEPS: tuple[str, ...] = ("files", "scrape", "refresh", "avatars")

_JAVSP_DIR_GLOB = "JavSP-*"
_JAVSP_EXE = "JavSP.exe"
_GFRIENDS_DIR_GLOB = "Gfriends-Inputer-*"
_GFRIENDS_EXE = "Gfriends Inputer.exe"


class ConfigError(RuntimeError):
    """配置或环境不满足要求，调用方应以退出码 2 结束。"""


@dataclass(frozen=True)
class JavSpApp:
    """JavSP 可执行文件与运行参数。"""

    exe: Path
    workdir: Path
    config_path: Path
    timeout: int
    move_files: bool
    input_dir: Path
    library_dir: Path
    minimum_size: int
    extensions: tuple[str, ...]
    ignored_patterns: tuple[str, ...]
    skip_nfo_dir: bool
    raw_config: str


@dataclass(frozen=True)
class GfriendsApp:
    """Gfriends Inputer 可执行文件与运行参数。"""

    exe: Path
    home: Path
    config_path: Path
    timeout: int


@dataclass(frozen=True)
class EmbySettings:
    """Emby 连接信息。"""

    host: str
    api_key: str
    library_name: str
    refresh_timeout: int
    refresh_grace: int


@dataclass(frozen=True)
class Settings:
    """一次运行所需的全部配置。"""

    base_dir: Path
    log_dir: Path
    steps: tuple[str, ...]
    dry_run: bool
    javsp: JavSpApp
    gfriends: GfriendsApp
    emby: EmbySettings


# ---------------------------------------------------------------- 基础工具


def app_base_dir() -> Path:
    """源码运行时为项目根目录，PyInstaller 打包后为 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _search_roots(base_dir: Path) -> list[Path]:
    """返回向上查找上游程序的目录序列（基准目录、上一级、上两级）。"""
    roots = [base_dir, base_dir.parent, base_dir.parent.parent]
    unique: list[Path] = []
    for root in roots:
        if root not in unique:
            unique.append(root)
    return unique


def _version_key(path: Path) -> tuple[int, ...]:
    """从目录名提取数字段用于自然排序（JavSP-1.8.10 > JavSP-1.8.2）。"""
    return tuple(int(i) for i in re.findall(r"\d+", path.name))


def _find_exe(base_dir: Path, dir_glob: str, exe_name: str) -> Path:
    tried: list[Path] = []
    for root in _search_roots(base_dir):
        try:
            candidates = sorted(root.glob(dir_glob), key=_version_key, reverse=True)
        except OSError:
            continue
        for candidate in candidates:
            exe = candidate / exe_name
            tried.append(exe)
            if exe.is_file():
                return exe
    hint = "、".join(str(p) for p in tried) if tried else f"{base_dir}\\{dir_glob}\\{exe_name}"
    raise ConfigError(f"未找到 {exe_name}，已尝试：{hint}\n请把上游程序放在项目上一级目录，或在 config.toml 中指定路径。")


# ---------------------------------------------------------------- YAML 读取


def _yaml_scalar(text: str, key: str) -> str:
    """取简单标量键的值（第一处匹配），去掉行尾注释与引号。"""
    match = re.search(rf"^[ \t]*{re.escape(key)}:[ \t]*(?P<value>[^\r\n#]*)$", text, re.MULTILINE)
    if not match:
        raise ConfigError(f"JavSP 配置缺少键：{key}")
    value = match.group("value").strip()
    if value[:1] in {"'", '"'} and value[-1:] == value[:1] and len(value) >= 2:
        value = value[1:-1]
    return value


def _split_yaml_items(body: str) -> list[str]:
    """拆分单行 YAML 列表中的元素，兼容带引号与不带引号两种写法。"""
    inner = body.strip()[1:-1]
    items: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    for char in inner:
        if quote:
            buffer.append(char)
            if char == quote:
                quote = None
        elif char in {"'", '"'}:
            quote = char
            buffer.append(char)
        elif char == ",":
            items.append("".join(buffer))
            buffer = []
        else:
            buffer.append(char)
    items.append("".join(buffer))

    result: list[str] = []
    for item in items:
        value = item.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if value:
            result.append(value)
    return result


def _yaml_list(text: str, key: str) -> list[str]:
    """取单行 YAML 列表（``key: ['a', 'b']`` 或 ``key: [.mp4, .mkv]``）。"""
    match = re.search(rf"^[ \t]*{re.escape(key)}:[ \t]*(?P<value>\[[^\r\n]*\])\s*$", text, re.MULTILINE)
    if not match:
        raise ConfigError(f"JavSP 配置缺少列表键或格式不受支持（需单行列表）：{key}")
    return _split_yaml_items(match.group("value"))


def _dump_yaml_list(items: list[str]) -> str:
    """按 YAML 单引号规则输出列表（反斜杠不转义，单引号成对转义）。"""
    return "[" + ", ".join("'" + item.replace("'", "''") + "'" for item in items) + "]"


def _yaml_truthy(value: str) -> bool:
    return value.strip().lower() in {"yes", "true", "on", "1"}


_SIZE_UNITS = {
    "": 1,
    "B": 1,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "TB": 1000**4,
    "KIB": 1024,
    "MIB": 1024**2,
    "GIB": 1024**3,
    "TIB": 1024**4,
}


def parse_byte_size(text: str) -> int:
    """解析 ``232MiB`` / ``1.5GB`` 这类大小，返回字节数。"""
    match = re.fullmatch(r"\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z]*)\s*", text)
    if not match:
        raise ConfigError(f"无法解析文件大小：{text}")
    unit = match.group("unit").upper()
    if unit not in _SIZE_UNITS:
        raise ConfigError(f"无法识别的文件大小单位：{text}")
    return int(float(match.group("num")) * _SIZE_UNITS[unit])


def patch_yaml_scalar(text: str, key: str, value: str) -> str:
    """替换 YAML 中某个标量键的值，保留缩进、冒号后的空格与其余内容。"""
    pattern = re.compile(
        rf"^(?P<prefix>[ \t]*{re.escape(key)}:)(?P<sep>[ \t]*)[^\r\n]*$", re.MULTILINE
    )
    if not pattern.search(text):
        raise ConfigError(f"JavSP 配置缺少键，无法改写：{key}")
    return pattern.sub(
        lambda m: f"{m.group('prefix')}{m.group('sep') or ' '}{value}", text, count=1
    )


def patch_yaml_list(text: str, key: str, values: list[str]) -> str:
    """替换 YAML 中某个单行列表键的全部元素，保留缩进与冒号后的空格。"""
    pattern = re.compile(
        rf"^(?P<prefix>[ \t]*{re.escape(key)}:)(?P<sep>[ \t]*)\[[^\r\n]*\][ \t]*$", re.MULTILINE
    )
    if not pattern.search(text):
        raise ConfigError(f"JavSP 配置缺少列表键，无法改写：{key}")
    return pattern.sub(
        lambda m: f"{m.group('prefix')}{m.group('sep') or ' '}{_dump_yaml_list(values)}",
        text,
        count=1,
    )


def library_dir_from_pattern(pattern: str) -> Path:
    """从 ``G:\\电影\\小电影\\{actress}\\...`` 推导媒体库根目录。"""
    cleaned = pattern.strip().strip("'\"")
    index = cleaned.find("{")
    if index <= 0:
        raise ConfigError(f"无法从命名规则推导媒体库目录：{pattern}")
    prefix = cleaned[:index].rstrip("\\/")
    if not prefix:
        raise ConfigError(f"无法从命名规则推导媒体库目录：{pattern}")
    return Path(prefix)


def render_javsp_config(
    raw_config: str, *, input_dir: Path, extra_ignored: tuple[str, ...] = ()
) -> str:
    """生成无人值守的 JavSP 配置文本（不修改用户的 config.yml）。

    改写项：待处理目录、关闭人工核对番号、关闭交互、关闭更新检查与自动更新，
    并把 javflow 的隔离目录加入忽略规则，避免下一轮重复扫描。
    """
    text = patch_yaml_scalar(raw_config, "input_directory", str(input_dir))
    # 1.8.3 打包版把 `manual: no` 当作真值，必须写 false 才会关闭人工核对
    text = patch_yaml_scalar(text, "manual", "false")
    text = patch_yaml_scalar(text, "interactive", "false")
    text = patch_yaml_scalar(text, "check_update", "false")
    text = patch_yaml_scalar(text, "auto_update", "false")

    patterns = _yaml_list(text, "ignored_folder_name_pattern")
    merged = list(patterns)
    for name in extra_ignored:
        pattern = f"^{re.escape(name)}$"
        if pattern not in merged:
            merged.append(pattern)
    return patch_yaml_list(text, "ignored_folder_name_pattern", merged)


# ---------------------------------------------------------------- 配置组装


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件 {path}：{exc}") from exc


def _load_toml(config_path: Path | None, base_dir: Path) -> tuple[dict, Path]:
    if config_path is not None:
        if not config_path.is_file():
            raise ConfigError(f"指定的配置文件不存在：{config_path}")
        with config_path.open("rb") as handle:
            return tomllib.load(handle), config_path.parent
    for directory in (base_dir, base_dir.parent):
        for name in ("config.toml", "config.example.toml"):
            candidate = directory / name
            if candidate.is_file():
                with candidate.open("rb") as handle:
                    return tomllib.load(handle), candidate.parent
    return {}, base_dir


def _table(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def _resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def _require_dir(path: Path, what: str) -> Path:
    if not path.is_dir():
        raise ConfigError(f"{what}不存在：{path}")
    return path


def _parse_emby_ini(path: Path) -> tuple[str, str]:
    parser = configparser.ConfigParser()
    try:
        parser.read(path, encoding="utf-8-sig")
        host = parser.get("媒体服务器", "Host_Url").strip()
        api_key = parser.get("媒体服务器", "Host_API").strip()
    except (configparser.Error, KeyError) as exc:
        raise ConfigError(f"无法从 {path} 读取 Emby 地址与 API 密钥：{exc}") from exc
    if not host or not api_key:
        raise ConfigError(f"{path} 中的 Host_Url / Host_API 为空，请先配置 Gfriends Inputer。")
    return host if host.endswith("/") else host + "/", api_key


def _parse_steps(raw: str | list | tuple | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if not raw:
        return default
    if isinstance(raw, (list, tuple)):
        items = tuple(str(item).strip().lower() for item in raw if str(item).strip())
    else:
        items = tuple(item.strip().lower() for item in str(raw).split(",") if item.strip())
    unknown = [item for item in items if item not in STEPS]
    if unknown:
        raise ConfigError(f"未知阶段：{', '.join(unknown)}（可选：{', '.join(STEPS)}）")
    if not items:
        raise ConfigError("--steps 不能为空")
    return tuple(dict.fromkeys(items))


def load_settings(
    *,
    config_path: Path | None = None,
    base_dir: Path | None = None,
    steps: str | None = None,
    dry_run: bool = False,
) -> Settings:
    """加载并校验配置，任何缺失都会抛出 :class:`ConfigError`。"""
    base = (base_dir or app_base_dir()).resolve()
    data, config_base = _load_toml(config_path, base)
    javsp_table = _table(data, "javsp")
    gfriends_table = _table(data, "gfriends")
    emby_table = _table(data, "emby")
    pipeline_table = _table(data, "pipeline")
    paths_table = _table(data, "paths")

    # -- JavSP 可执行文件与配置
    javsp_exe_override = javsp_table.get("exe")
    javsp_exe = _resolve(config_base, javsp_exe_override) if javsp_exe_override else _find_exe(
        base, _JAVSP_DIR_GLOB, _JAVSP_EXE
    )
    if not javsp_exe.is_file():
        raise ConfigError(f"JavSP 可执行文件不存在：{javsp_exe}")
    javsp_workdir = javsp_exe.parent
    config_override = javsp_table.get("config")
    javsp_config = (
        _resolve(config_base, config_override) if config_override else javsp_workdir / "config.yml"
    )
    if not javsp_config.is_file():
        raise ConfigError(f"JavSP 配置文件不存在：{javsp_config}")
    raw_config = _read_text(javsp_config)

    # -- JavSP 配置中的关键项
    input_override = paths_table.get("input_dir")
    library_override = paths_table.get("library_dir")
    if input_override:
        input_dir = _resolve(config_base, input_override)
    else:
        raw_input = _yaml_scalar(raw_config, "input_directory")
        if not raw_input:
            raise ConfigError(
                "JavSP 配置中的 scanner.input_directory 为空。\n"
                "请在 JavSP 的 config.yml 里填写待处理目录，或在 config.toml 的 [paths] input_dir 指定。"
            )
        input_dir = _resolve(base, raw_input)
    library_dir = (
        _resolve(config_base, library_override)
        if library_override
        else library_dir_from_pattern(_yaml_scalar(raw_config, "output_folder_pattern"))
    )
    _require_dir(input_dir, "待处理影片目录")
    _require_dir(library_dir, "媒体库目录")

    javsp_app = JavSpApp(
        exe=javsp_exe,
        workdir=javsp_workdir,
        config_path=javsp_config,
        timeout=int(javsp_table.get("timeout", 3600)),
        move_files=_yaml_truthy(_yaml_scalar(raw_config, "move_files")),
        input_dir=input_dir,
        library_dir=library_dir,
        minimum_size=parse_byte_size(_yaml_scalar(raw_config, "minimum_size")),
        extensions=tuple(item.lower() for item in _yaml_list(raw_config, "filename_extensions")),
        ignored_patterns=tuple(_yaml_list(raw_config, "ignored_folder_name_pattern")),
        skip_nfo_dir=_yaml_truthy(_yaml_scalar(raw_config, "skip_nfo_dir")),
        raw_config=raw_config,
    )

    # -- Gfriends Inputer
    gfriends_exe_override = gfriends_table.get("exe")
    gfriends_exe = _resolve(config_base, gfriends_exe_override) if gfriends_exe_override else _find_exe(
        base, _GFRIENDS_DIR_GLOB, _GFRIENDS_EXE
    )
    if not gfriends_exe.is_file():
        raise ConfigError(f"Gfriends Inputer 可执行文件不存在：{gfriends_exe}")
    gfriends_home = gfriends_exe.parent
    gfriends_config = gfriends_table.get("config")
    gfriends_config_path = (
        _resolve(config_base, gfriends_config) if gfriends_config else gfriends_home / "config.ini"
    )
    if not gfriends_config_path.is_file():
        raise ConfigError(
            f"Gfriends Inputer 配置文件不存在：{gfriends_config_path}\n"
            "（该程序固定读取运行目录下的 config.ini，请先运行一次并完成配置。）"
        )
    gfriends_app = GfriendsApp(
        exe=gfriends_exe,
        home=gfriends_home,
        config_path=gfriends_config_path,
        timeout=int(gfriends_table.get("timeout", 1800)),
    )

    # -- Emby：默认取 Gfriends 的配置，可被 config.toml 覆盖
    ini_host, ini_key = _parse_emby_ini(gfriends_config_path)
    host = str(emby_table.get("host") or ini_host).strip()
    api_key = str(emby_table.get("api_key") or ini_key).strip()
    if not host.endswith("/"):
        host += "/"
    emby = EmbySettings(
        host=host,
        api_key=api_key,
        library_name=str(emby_table.get("library_name") or ""),
        refresh_timeout=int(emby_table.get("refresh_timeout", 300)),
        refresh_grace=int(emby_table.get("refresh_grace", 30)),
    )

    log_dir = _resolve(config_base, str(pipeline_table.get("log_dir") or "logs"))
    steps_value = steps if steps is not None else pipeline_table.get("steps")

    return Settings(
        base_dir=base,
        log_dir=log_dir,
        steps=_parse_steps(steps_value, STEPS),
        dry_run=dry_run,
        javsp=javsp_app,
        gfriends=gfriends_app,
        emby=emby,
    )
