"""命令行入口。"""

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
        description="JavFlow：自包含的影片刮削/翻译/归档与演员头像补全（启动即执行，执行完自动退出）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "阶段说明：\n"
            "  files     盘点本地影片与媒体库演员\n"
            "  scrape    抓取元数据、翻译标题简介、下载封面、写 NFO 并归档\n"
            "  refresh   刷新 Emby 媒体库并等待扫描完成\n"
            "  avatars   下载/裁剪演员头像并导入 Emby\n"
            "  localize  把已有媒体库 NFO 的标题与简介汉化（原文件备份到结果目录）\n"
            "  tidy      整理已有媒体库：番号归一、演员分类合并、补全信息、清理残留目录\n"
            "  polish    修掉抓错的简介（页头/下载区）并重抓，修正标题里的机翻错误\n"
        ),
    )
    parser.add_argument("-c", "--config", type=Path, help="config.toml 路径（默认项目根目录）")
    parser.add_argument("--steps", metavar="LIST", help=f"只执行指定阶段，逗号分隔：{','.join(STEPS)}")
    parser.add_argument("--dry-run", action="store_true", help="只盘点/识别，不联网抓取、不改动文件")
    parser.add_argument("-v", "--verbose", action="store_true", help="控制台输出调试日志")
    parser.add_argument("--version", action="version", version=f"JavFlow {__version__}")
    return parser


def _configure_stdio() -> None:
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
        except Exception:  # noqa: BLE001 - 无控制台时忽略
            pass


def setup_logging(log_dir: Path, verbose: bool) -> tuple[logging.Logger, Path]:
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
    print(f"  待处理目录：{settings.input_dir}")
    print(f"  媒体库目录：{settings.library_dir}")
    print(f"  站点：{'、'.join(settings.scraper.sites)}；翻译：{settings.translate.engine} → {settings.translate.target}")
    print(f"  代理：{settings.network.proxy or '不使用'}")
    print(f"  Emby：{settings.emby.host or '未配置'}")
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

    from .pipeline import run_pipeline

    result = run_pipeline(settings, logger, log_file)
    return result.exit_code


def entry() -> None:
    _configure_stdio()
    try:
        code = main()
    except KeyboardInterrupt:
        print("\n× 已中断", file=sys.stderr)
        code = EXIT_FAILED
    except Exception as exc:  # noqa: BLE001 - 顶层兜底，避免双击闪退无提示
        print(f"× 运行失败：{exc}", file=sys.stderr)
        logging.getLogger("javflow").exception("未捕获的异常")
        code = EXIT_FAILED
    sys.exit(code)
