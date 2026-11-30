"""命令行入口：参数解析、日志初始化与退出码。"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import STEPS, ConfigError, Settings, app_base_dir, load_settings

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="javflow",
        description="JavFlow：JavSP 与 Gfriends Inputer 一体化流水线（启动即执行，执行完自动退出）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "阶段说明：\n"
            "  files    盘点本地影片文件与媒体库演员\n"
            "  scrape   调用 JavSP 刮削整理（非交互，失败隔离）\n"
            "  refresh  刷新 Emby 媒体库并等待扫描完成\n"
            "  avatars  盘点本地头像并调用 Gfriends 补全\n"
        ),
    )
    parser.add_argument("-c", "--config", type=Path, help="config.toml 路径（默认自动查找）")
    parser.add_argument(
        "--steps",
        metavar="LIST",
        help=f"只执行指定阶段，逗号分隔，可选：{','.join(STEPS)}",
    )
    parser.add_argument("--dry-run", action="store_true", help="只读取与盘点，不运行上游程序、不改动文件")
    parser.add_argument("-v", "--verbose", action="store_true", help="控制台输出调试日志")
    parser.add_argument("--version", action="version", version=f"JavFlow {__version__}")
    return parser


def setup_logging(log_dir: Path, verbose: bool) -> tuple[logging.Logger, Path]:
    """同时写控制台与日志文件，返回 logger 与日志文件路径。"""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"javflow-{datetime.now():%Y%m%d-%H%M%S}.log"

    logger = logging.getLogger("javflow")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    logger.propagate = False

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))

    console_handler = logging.StreamHandler(stream=sys.stderr)
    console_handler.setLevel(logging.DEBUG if verbose else logging.WARNING)
    console_handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger, log_file


def print_settings(settings: Settings, log_file: Path) -> None:
    print(f"JavFlow {__version__}")
    print(f"  基准目录：{settings.base_dir}")
    print(f"  待处理目录：{settings.javsp.input_dir}")
    print(f"  媒体库目录：{settings.javsp.library_dir}")
    print(f"  JavSP：{settings.javsp.exe}")
    print(f"  Gfriends：{settings.gfriends.exe}")
    print(f"  Emby：{settings.emby.host}")
    print(f"  阶段：{' → '.join(settings.steps)}" + ("（dry-run）" if settings.dry_run else ""))
    print(f"  日志：{log_file}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        settings = load_settings(config_path=args.config, steps=args.steps, dry_run=args.dry_run)
    except ConfigError as exc:
        logger, _ = setup_logging(app_base_dir() / "logs", args.verbose)
        logger.error("配置错误：%s", exc)
        print(f"× 配置错误：{exc}", file=sys.stderr)
        return EXIT_CONFIG

    logger, log_file = setup_logging(settings.log_dir, args.verbose)
    print_settings(settings, log_file)
    logger.info("配置加载完成：base=%s input=%s library=%s", settings.base_dir, settings.javsp.input_dir, settings.javsp.library_dir)

    from .pipeline import run_pipeline  # 延迟导入，避免 --version 等场景加载无关模块

    result = run_pipeline(settings, logger, log_file)
    return result.exit_code


def _configure_stdio() -> None:
    """统一控制台编码：避免打包后在 GBK 控制台上因 ✔/→ 等字符抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:  # noqa: BLE001 - 无控制台（如重定向）时忽略
            pass


def entry() -> None:
    """控制台脚本入口，保证异常也以非零退出码结束。"""
    _configure_stdio()
    try:
        code = main()
    except KeyboardInterrupt:
        print("\n× 已中断", file=sys.stderr)
        code = EXIT_FAILED
    except Exception as exc:  # noqa: BLE001 - 顶层兜底，避免双击运行时闪退无提示
        print(f"× 运行失败：{exc}", file=sys.stderr)
        logging.getLogger("javflow").exception("未捕获的异常")
        code = EXIT_FAILED
    sys.exit(code)
