"""流水线编排：按阶段推进并在末尾汇总。

阶段顺序固定为 files → scrape → refresh → avatars；``--steps`` 可只跑子集。
每个阶段返回 :class:`StageOutcome`，异常在阶段内被捕获并标记为失败，不阻断后续阶段
（例如刮削全部失败时仍应刷新媒体库并补全已有演员的头像）。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .config import Settings
from .emby import EmbyClient, EmbyError, Library, Person
from .gfriends import GfriendsIndex, GfriendsReport, run_inputer
from .inventory import Inventory, build_inventory
from .javsp import ScrapeReport, scrape
from .progress import LiveStatus
from .scanner import FAILED_DIRNAME, InputScan, LibraryStats, human_size, scan_input, scan_library


@dataclass
class StageOutcome:
    """单个阶段的执行结果。"""

    name: str
    status: str
    message: str = ""
    metrics: dict = field(default_factory=dict)
    duration: float = 0.0


@dataclass
class PipelineResult:
    """整条流水线的结果。"""

    stages: list[StageOutcome] = field(default_factory=list)
    exit_code: int = 0

    @property
    def failed(self) -> list[StageOutcome]:
        return [stage for stage in self.stages if stage.status == "fail"]

    @property
    def status(self) -> str:
        if self.failed:
            return "failed"
        if any(stage.status == "warn" for stage in self.stages):
            return "partial"
        return "ok"

    def metrics(self) -> dict:
        return {stage.name: stage.metrics for stage in self.stages}


class Pipeline:
    """持有一次运行的上下文与阶段实现。"""

    def __init__(self, settings: Settings, logger: logging.Logger, log_file: Path | None = None) -> None:
        self.settings = settings
        self.logger = logger
        self.log_file = log_file
        self.input_scan: InputScan = InputScan()
        self.library: LibraryStats = LibraryStats()
        self.scrape: ScrapeReport | None = None
        self.emby: EmbyClient | None = None
        self.emby_library: Library | None = None
        self.persons: list[Person] = []
        self.inventory: Inventory | None = None
        self.gfriends: GfriendsReport | None = None
        self._library_scanned = False
        self._persons_loaded = False
        self.run_dir: Path = settings.log_dir / time.strftime("javflow-%Y%m%d-%H%M%S")
        self._handlers = {
            "files": self._stage_files,
            "scrape": self._stage_scrape,
            "refresh": self._stage_refresh,
            "avatars": self._stage_avatars,
        }

    # ------------------------------------------------------------ 入口

    def run(self) -> PipelineResult:
        result = PipelineResult()
        started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        print(f"JavFlow {__version__} 开始执行（{'dry-run' if self.settings.dry_run else '正式运行'}）")
        total = len(self.settings.steps)
        for index, name in enumerate(self.settings.steps, start=1):
            print(f"\n▶ [{index}/{total}] {_STAGE_TITLES[name]}")
            started = time.monotonic()
            handler = self._handlers.get(name)
            if handler is None:
                outcome = StageOutcome(name=name, status="skip", message="阶段尚未实现")
            else:
                try:
                    outcome = handler()
                except Exception as exc:  # noqa: BLE001 - 单阶段失败不阻断整条流水线
                    self.logger.exception("阶段 %s 失败", name)
                    outcome = StageOutcome(name=name, status="fail", message=str(exc))
            outcome.duration = time.monotonic() - started
            result.stages.append(outcome)
            mark = {"ok": "√", "warn": "!", "skip": "-", "fail": "×"}.get(outcome.status, "?")
            print(f"  {mark} {outcome.message}（{outcome.duration:.1f}s）")
        result.exit_code = 1 if result.failed else 0

        from .report import render_console, write_artifacts  # 延迟导入，避免循环

        write_artifacts(self, result, started_at)
        print(render_console(self, result, self.log_file))
        self.logger.info("流水线结束：status=%s，exit=%s", result.status, result.exit_code)
        return result

    # ------------------------------------------------------------ 阶段

    def _stage_files(self) -> StageOutcome:
        javsp = self.settings.javsp
        self.input_scan = scan_input(
            javsp.input_dir,
            extensions=javsp.extensions,
            minimum_size=javsp.minimum_size,
            ignored_patterns=javsp.ignored_patterns,
            skip_nfo_dir=javsp.skip_nfo_dir,
        )
        self.library = scan_library(javsp.library_dir)
        self._library_scanned = True
        scan = self.input_scan
        lib = self.library
        print(f"  待整理影片：{len(scan.files)} 个（{human_size(scan.total_size)}）")
        print(f"  媒体库：{lib.films} 部影片，{lib.actress_count} 位演员")
        if scan.skipped_small:
            print(f"  跳过小于阈值的文件：{scan.skipped_small} 个")
        if lib.missing_nfo_dirs:
            print(f"  缺少 NFO 的目录：{lib.missing_nfo_dirs} 个")
        if lib.orphan_nfo_dirs:
            print(f"  仅有 NFO、影片已删除的目录：{lib.orphan_nfo_dirs} 个")
        if lib.bad_nfo:
            print(f"  无法解析的 NFO：{lib.bad_nfo} 个")
        metrics = {
            "input_files": len(scan.files),
            "input_bytes": scan.total_size,
            "library_films": lib.films,
            "actresses": lib.actress_count,
            "missing_nfo_dirs": lib.missing_nfo_dirs,
            "orphan_nfo_dirs": lib.orphan_nfo_dirs,
        }
        return StageOutcome(
            name="files",
            status="ok",
            message=f"待整理 {len(scan.files)} 个，媒体库 {lib.films} 部 / {lib.actress_count} 位演员",
            metrics=metrics,
        )

    def _stage_scrape(self) -> StageOutcome:
        report = scrape(self.settings, self.logger, self.run_dir)
        self.scrape = report
        metrics = {
            "pending": report.pending,
            "processed": report.processed,
            "failed": len(report.failed),
            "quarantined": report.quarantined,
            "skipped": report.skipped,
        }
        if report.skipped:
            print(f"  {report.skipped}")
            return StageOutcome(name="scrape", status="skip", message=report.skipped, metrics=metrics)

        print(f"  整理完成：{report.processed} 个")
        if report.failed:
            print(f"  整理失败：{len(report.failed)} 个（已移入 {FAILED_DIRNAME}）")
            for item in report.failed[:5]:
                print(f"    - {item.path.name}：{item.reason}")
            if len(report.failed) > 5:
                print(f"    …… 其余 {len(report.failed) - 5} 个见日志")
        status = "ok" if not report.failed else ("fail" if report.processed == 0 else "warn")
        message = f"完成 {report.processed} 个，失败 {len(report.failed)} 个"
        return StageOutcome(name="scrape", status=status, message=message, metrics=metrics)

    def _stage_refresh(self) -> StageOutcome:
        emby = self.settings.emby
        client = EmbyClient(emby.host, emby.api_key)
        library = client.find_library(self.settings.javsp.library_dir)
        self.emby = client
        self.emby_library = library
        print(f"  媒体库：{library.name}（{library.id}）")

        scan_result = "dry-run"
        if not self.settings.dry_run:
            scan_result = client.wait_refresh(timeout=emby.refresh_timeout, grace=emby.refresh_grace)
        people = client.persons(library.id)
        self.persons = people
        self._persons_loaded = True
        with_image = sum(1 for person in people if person.has_image)
        print(f"  演职人员：{len(people)} 人，其中 {with_image} 人有头像")
        print(f"  扫描任务：{_SCAN_LABELS.get(scan_result, scan_result)}")

        metrics = {
            "library_id": library.id,
            "persons": len(people),
            "persons_with_image": with_image,
            "scan": scan_result,
        }
        status = "warn" if scan_result == "timeout" else "ok"
        message = f"{len(people)} 人（{with_image} 人有头像）"
        return StageOutcome(name="refresh", status=status, message=message, metrics=metrics)

    # ------------------------------------------------------------ 头像

    def _ensure_library(self) -> None:
        if not self._library_scanned:
            self.library = scan_library(self.settings.javsp.library_dir)
            self._library_scanned = True

    @property
    def library_scanned(self) -> bool:
        return self._library_scanned

    def _ensure_persons(self) -> None:
        """未跑 refresh 阶段时，按需只读拉取人员；失败则退化为纯本地盘点。"""
        if self._persons_loaded:
            return
        try:
            client = self.emby or EmbyClient(self.settings.emby.host, self.settings.emby.api_key)
            library = self.emby_library or client.find_library(self.settings.javsp.library_dir)
            people = client.persons(library.id)
        except EmbyError as exc:
            print(f"  ! 无法连接 Emby，仅使用本地头像来源：{exc}")
            self.logger.warning("无法连接 Emby，仅使用本地头像来源：%s", exc)
            self._persons_loaded = False
            return
        self.emby = client
        self.emby_library = library
        self.persons = people
        self._persons_loaded = True

    def _stage_avatars(self) -> StageOutcome:
        # 本轮整理过影片时重新盘点媒体库，保证新入库的演员参与头像盘点
        if self.scrape is not None and self.scrape.processed > 0:
            self.library = scan_library(self.settings.javsp.library_dir)
            self._library_scanned = True
        self._ensure_library()
        self._ensure_persons()
        index = GfriendsIndex(self.settings.gfriends.home)
        inventory = self._refresh_inventory(index)

        print(f"  演员：{inventory.total} 位；状态：{inventory.summary()}")
        if not index.has_repo_tree:
            print(f"  ! 未找到仓库索引 {index.filetree_path}，请先运行一次 Gfriends Inputer")
        else:
            print(f"  仓库索引：{index.repo_count} 条")
        actionable = inventory.actionable
        if actionable:
            sample = "、".join(f"{item.name}（{item.label}）" for item in actionable[:8])
            print(f"  待补全：{len(actionable)} 位，例如 {sample}")
        missing = inventory.missing
        if missing:
            print(f"  无头像来源：{len(missing)} 位（本地与仓库都没有）")
        unmatched = inventory.counts.get("unmatched", 0)
        if unmatched:
            print(f"  Emby 无此人：{unmatched} 位（影片可能尚未被媒体库识别）")

        report: GfriendsReport | None = None
        uploaded = 0
        status = "ok"
        message = f"{inventory.total} 位演员，待补全 {len(actionable)} 位"
        if not self._persons_loaded:
            status = "warn"
            message += "（Emby 不可用，仅本地盘点）"
        elif not self.settings.dry_run:
            initial_with_image = sum(1 for person in self.persons if person.has_image)
            # 1) 本地/缓存头像直接上传：上游的增量逻辑不会重复导入这些文件
            uploaded = self._import_local_avatars(inventory, index)
            if uploaded:
                if self.emby and self.emby_library:
                    self.persons = self.emby.persons(self.emby_library.id)
                inventory = self._refresh_inventory(index)
                print(f"  本地头像直传：{uploaded} 枚")

            # 2) 交给 Gfriends 下载仓库头像并处理增量更新
            print("  调用 Gfriends Inputer 补全头像……")
            report = run_inputer(self.settings, self.logger)
            self.gfriends = report
            if report.skipped:
                status = "warn"
                message = f"{inventory.total} 位演员，已导入 {initial_with_image} 位（跳过 Gfriends：{report.skipped}）"
                print(f"  ! 跳过 Gfriends：{report.skipped}")
            elif report.timed_out:
                status = "fail"
                message = f"头像补全超时（{report.duration:.0f}s）"
                print(f"  × 头像补全超时（{report.duration:.0f}s）")
            else:
                if self.emby and self.emby_library:
                    self.persons = self.emby.persons(self.emby_library.id)
                final_with_image = sum(1 for person in self.persons if person.has_image)
                report.persons_with_image_before = initial_with_image
                report.persons_with_image_after = final_with_image
                inventory = self._refresh_inventory(index)
                print(
                    f"  完成：本地直传 {uploaded} 枚，上游报告导入 {report.imported} 枚，"
                    f"库内头像 {initial_with_image} → {final_with_image}，"
                    f"剩余待补全 {len(inventory.actionable)} 位"
                )
                message = (
                    f"{inventory.total} 位演员，已导入 {inventory.counts.get('imported', 0)} 位，"
                    f"待补全 {len(inventory.actionable)} 位"
                )
                if inventory.actionable:
                    status = "warn"

        remaining = inventory.actionable
        if remaining and status == "ok":
            message += f"，剩余 {len(remaining)} 位无可用来源"
        metrics = {
            "actresses": inventory.total,
            "imported": inventory.counts.get("imported", 0),
            "actionable": len(remaining),
            "missing": len(inventory.missing),
            "repo_count": index.repo_count,
            "emby_available": self._persons_loaded,
            "uploaded_local": uploaded,
            "imported_by_gfriends": report.imported if report else 0,
            "image_delta": report.added if report else 0,
        }
        return StageOutcome(name="avatars", status=status, message=message, metrics=metrics)

    def _import_local_avatars(self, inventory: Inventory, index: GfriendsIndex) -> int:
        """把 Avatar/ 与 image/ 中已有、但 Emby 缺头像的演员直接上传。"""
        if self.emby is None:
            return 0
        candidates = [
            entry
            for entry in inventory.entries
            if entry.status in {"local", "cached"} and entry.person_id
        ]
        if not candidates:
            return 0
        status = LiveStatus("本地头像直传") if len(candidates) > 3 else None
        uploaded = 0
        try:
            for position, entry in enumerate(candidates, start=1):
                path = index.find_local_file(entry.name)
                if path is None:
                    continue
                if status is not None:
                    status.update(f"{entry.name}（{position}/{len(candidates)}）")
                try:
                    self.emby.upload_person_image(entry.person_id or "", path.read_bytes())
                    uploaded += 1
                    self.logger.info("直传头像：%s <- %s", entry.name, path)
                except (EmbyError, OSError) as exc:
                    self.logger.warning("直传头像失败 %s：%s", entry.name, exc)
        finally:
            if status is not None:
                status.close()
        return uploaded

    def _refresh_inventory(self, index: GfriendsIndex, *, persist: bool = True) -> Inventory:
        inventory = build_inventory(
            self.library.actresses,
            self.persons if self._persons_loaded else None,
            index,
        )
        if persist:
            self.inventory = inventory
        return inventory


_STAGE_TITLES = {
    "files": "本地文件盘点",
    "scrape": "刮削整理（JavSP）",
    "refresh": "刷新媒体库（Emby）",
    "avatars": "头像盘点与补全（Gfriends）",
}

_SCAN_LABELS = {
    "completed": "已完成新一轮扫描",
    "idle": "未触发新扫描（媒体库可能已是最新）",
    "dry-run": "dry-run：跳过刷新",
    "timeout": "等待超时（继续执行）",
}


def run_pipeline(
    settings: Settings, logger: logging.Logger, log_file: Path | None = None
) -> PipelineResult:
    """按配置的阶段顺序执行流水线。"""
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return Pipeline(settings, logger, log_file).run()
