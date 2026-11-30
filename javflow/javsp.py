"""JavSP 集成：生成非交互配置、批量执行与失败隔离。"""

from __future__ import annotations

import logging
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Settings, render_javsp_config
from .progress import LiveStatus
from .runner import RunResult, run_command
from .scanner import FAILED_DIRNAME, STAGE_DIRNAME, MediaFile, scan_input

#: 上游表示“没有找到任何可整理的影片”的输出片段
_NO_FILES_HINT = "未找到影片文件"

#: tqdm 进度条：``整理影片:  62%|...`` / ``步骤:  50%|...``
_TQDM_PERCENT = re.compile(r"(整理影片|步骤)\s*[:：]?\s*(\d+)\s*%")
_ACTIVE_FILE = re.compile(r"正在整理[:：]\s*(.+)")


def progress_text(segment: str) -> str | None:
    """把 JavSP 的一条输出映射为控制台进度文案（返回 None 表示忽略）。"""
    match = _TQDM_PERCENT.search(segment)
    if match:
        return f"{match.group(1)} {match.group(2)}%"
    match = _ACTIVE_FILE.search(segment)
    if match:
        return f"整理：{match.group(1).strip()}"
    if _NO_FILES_HINT in segment:
        return "未识别到可整理的影片"
    if "扫描影片文件" in segment:
        return "扫描影片文件…"
    return None


@dataclass
class FailedFile:
    """一个整理失败的文件。"""

    path: Path
    reason: str


@dataclass
class ScrapeReport:
    """刮削阶段的结果。"""

    pending: int = 0
    processed: int = 0
    failed: list[FailedFile] = field(default_factory=list)
    quarantined: int = 0
    skipped: str = ""
    config_path: Path | None = None
    duration: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.failed and not self.skipped.startswith("错误")


Runner = Callable[..., RunResult]


def _tail(text: str, limit: int = 5, width: int = 240) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " | ".join(lines[-limit:])[:width]


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 1000):
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate
    return path


def _move(source: Path, destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    target = _unique_path(destination)
    shutil.move(str(source), str(target))
    return target


def recover_stage(input_dir: Path, logger: logging.Logger) -> int:
    """把上次崩溃留在隔离目录里的文件移回待处理目录。

    只要有文件无法移回就抛错并保留目录，避免 ``rmtree`` 把未恢复的文件删掉。
    """
    stage_dir = input_dir / STAGE_DIRNAME
    if not stage_dir.is_dir():
        return 0
    moved = 0
    failed = 0
    for path in sorted(stage_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(stage_dir)
        try:
            _move(path, input_dir / relative)
            moved += 1
        except OSError as exc:
            failed += 1
            logger.error("无法恢复隔离文件 %s：%s", path, exc)
    if failed:
        raise RuntimeError(
            f"隔离目录 {stage_dir} 中有 {failed} 个文件无法移回，已保留该目录，请手动处理"
        )
    shutil.rmtree(stage_dir, ignore_errors=True)
    if moved:
        logger.info("已从隔离目录恢复 %s 个文件", moved)
    return moved


def _scan(settings: Settings):
    javsp = settings.javsp
    return scan_input(
        javsp.input_dir,
        extensions=javsp.extensions,
        minimum_size=javsp.minimum_size,
        ignored_patterns=javsp.ignored_patterns,
        skip_nfo_dir=javsp.skip_nfo_dir,
    )


def _write_config(
    settings: Settings,
    run_dir: Path,
    logger: logging.Logger,
    *,
    input_dir: Path | None = None,
    name: str = "javsp.config.yml",
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    config_path = run_dir / name
    text = render_javsp_config(
        settings.javsp.raw_config,
        input_dir=input_dir or settings.javsp.input_dir,
        extra_ignored=(STAGE_DIRNAME, FAILED_DIRNAME),
    )
    config_path.write_text(text, encoding="utf-8")

    # 1.8.3 会把命令行参数写进自身目录下的 override.yml（GBK 编码），
    # 该文件既会覆盖我们的配置，又会在中文路径下导致启动解码失败。
    legacy_override = settings.javsp.workdir / "override.yml"
    if legacy_override.exists():
        logger.warning(
            "检测到 %s，它可能覆盖本次生成的非交互配置；如整理行为异常请删除该文件。",
            legacy_override,
        )
    return config_path


def _run_javsp(
    settings: Settings,
    config_path: Path,
    logger: logging.Logger,
    runner: Runner,
    *,
    title: str = "JavSP",
) -> RunResult:
    # 不传 -i：打包版会把命令行参数写进 override.yml（GBK），中文路径下会解码失败
    status = LiveStatus(title)
    try:
        return runner(
            [str(settings.javsp.exe), "-c", str(config_path)],
            cwd=settings.javsp.workdir,
            timeout=settings.javsp.timeout,
            log=logger,
            on_segment=lambda text: _update_status(status, text),
        )
    finally:
        status.close()


def _update_status(status: LiveStatus, text: str) -> None:
    mapped = progress_text(text)
    if mapped:
        status.update(mapped)


def scrape(
    settings: Settings,
    logger: logging.Logger,
    run_dir: Path,
    *,
    runner: Runner = run_command,
) -> ScrapeReport:
    """批量整理；失败时逐文件隔离，避免上游“单部失败中断整批”。"""
    started = time.monotonic()
    report = ScrapeReport()
    javsp = settings.javsp
    if not javsp.input_dir.is_dir():
        report.skipped = f"待处理目录不存在：{javsp.input_dir}"
        return report

    recover_note = ""
    if settings.dry_run:
        stage_dir = javsp.input_dir / STAGE_DIRNAME
        if stage_dir.is_dir():
            pending = sum(1 for path in stage_dir.rglob("*") if path.is_file())
            if pending:
                recover_note = f"隔离目录中还有 {pending} 个文件未恢复（dry-run 不移动）"
    else:
        recover_stage(javsp.input_dir, logger)

    before = _scan(settings)
    report.pending = len(before.files)
    if not before.files:
        report.skipped = "待处理目录没有可整理的影片"
        if recover_note:
            report.skipped += f"；{recover_note}"
        report.duration = time.monotonic() - started
        return report

    if settings.dry_run:
        report.skipped = "dry-run：跳过 JavSP 执行"
        if recover_note:
            report.skipped += f"；{recover_note}"
        report.duration = time.monotonic() - started
        return report

    report.config_path = _write_config(settings, run_dir, logger)
    logger.info("开始批量整理 %s 个文件", report.pending)
    run_started = time.time()
    batch = _run_javsp(settings, report.config_path, logger, runner)
    logger.info("批量整理结束：退出码=%s，耗时=%.1fs", batch.code, batch.duration)

    remaining = _remaining(before.files, run_started)
    report.processed = report.pending - len(remaining)

    if remaining and not javsp.move_files:
        report.failed = [
            FailedFile(path=item.path, reason=f"整理未完成且未开启移动文件，无法隔离（退出码 {batch.code}）")
            for item in remaining
        ]
        report.duration = time.monotonic() - started
        return report

    if remaining and _NO_FILES_HINT in batch.output and report.processed == 0:
        # 上游根本没识别出任何影片，逐文件重跑不会有不同结果，直接隔离
        input_dir = javsp.input_dir
        pairs = []
        for item in remaining:
            report.failed.append(FailedFile(path=item.path, reason="JavSP 未能识别番号"))
            try:
                pairs.append((item.path, item.path.relative_to(input_dir)))
            except ValueError:
                pairs.append((item.path, Path(item.path.name)))
        report.quarantined = _quarantine(settings, pairs, logger)
        report.duration = time.monotonic() - started
        return report

    if remaining:
        logger.info("批量整理后仍有 %s 个文件，开始逐文件隔离", len(remaining))
        report.quarantined += _isolate(settings, remaining, report, logger, runner, run_dir)

    report.duration = time.monotonic() - started
    return report


def _remaining(files: list[MediaFile], run_started: float) -> list[MediaFile]:
    """批量执行后仍未整理完成的文件。

    - 文件被移走（``move_files: true``）→ 已整理；
    - 文件仍在，但同目录出现了本轮写入的 ``movie.nfo``（``move_files: false``）→ 已整理。
    """
    still_there: list[MediaFile] = []
    for item in files:
        if not item.path.exists():
            continue
        nfo_path = item.path.with_name("movie.nfo")
        try:
            if nfo_path.exists() and nfo_path.stat().st_mtime >= run_started:
                continue
        except OSError:
            pass
        still_there.append(item)
    return still_there


def _isolate(
    settings: Settings,
    remaining: list[MediaFile],
    report: ScrapeReport,
    logger: logging.Logger,
    runner: Runner,
    run_dir: Path,
) -> int:
    """逐文件隔离执行：成功则计入 processed，失败则移入 #整理失败。"""
    input_dir = settings.javsp.input_dir
    stage_dir = input_dir / STAGE_DIRNAME
    stage_dir.mkdir(parents=True, exist_ok=True)
    stage_config = _write_config(
        settings, run_dir, logger, input_dir=stage_dir, name="javsp.isolate.yml"
    )
    quarantined = 0

    for item in remaining:
        if not item.path.exists():
            report.processed += 1
            continue
        try:
            relative = item.path.relative_to(input_dir)
        except ValueError:
            relative = Path(item.path.name)

        staged = stage_dir / relative
        try:
            _move(item.path, staged)
        except OSError as exc:
            report.failed.append(FailedFile(path=item.path, reason=f"无法移入隔离目录：{exc}"))
            continue

        result = _run_javsp(settings, stage_config, logger, runner, title="JavSP 隔离重试")
        if not staged.exists():
            report.processed += 1
            logger.info("隔离执行成功：%s", item.path.name)
        else:
            reason = f"退出码 {result.code}" + (f"：{_tail(result.output)}" if result.output.strip() else "")
            report.failed.append(FailedFile(path=item.path, reason=reason))
            if _quarantine(settings, [(staged, relative)], logger):
                quarantined += 1
        shutil.rmtree(stage_dir, ignore_errors=True)
        stage_dir.mkdir(parents=True, exist_ok=True)

    shutil.rmtree(stage_dir, ignore_errors=True)
    return quarantined


def _quarantine(settings: Settings, files: list[tuple[Path, Path]], logger: logging.Logger) -> int:
    """把无法整理的文件移入 ``#整理失败`` 目录（第二个元素为保留的相对路径）。"""
    failed_root = settings.javsp.input_dir / FAILED_DIRNAME
    moved = 0
    for source, relative in files:
        if not source.exists():
            continue
        try:
            target = _move(source, failed_root / relative)
            logger.warning("整理失败，已移入：%s", target)
            moved += 1
        except OSError as exc:
            logger.error("无法移动失败文件 %s：%s", source, exc)
    return moved
