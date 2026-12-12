"""流水线：本地文件 → 刮削翻译归档 → 刷新 Emby → 头像补全。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import __version__
from .avatars import AvatarStore
from .config import Settings
from .emby import EmbyClient, EmbyError, Library, Person
from .glossary import Glossary
from .http import HttpClient
from .identify import identify
from .inventory import Inventory, build_inventory
from .localize import localize
from .models import Movie, VideoId
from .organize import move_video, save_images, strip_actress_suffix, target_dir, write_nfo
from .polish import polish
from .progress import LiveStatus, render_scrape_failure, render_scrape_item
from .scanner import InputScan, LibraryStats, human_size, scan_input, scan_library
from .scrapers import Scraper, scrape
from .scrapers.fanza import FanzaScraper
from .scrapers.jav321 import Jav321Scraper
from .scrapers.javdb import JavDbScraper
from .tidy import (
    apply_plan,
    build_plan,
    folder_actress,
    harvest_casts,
    load_cached_cast,
    orphan_dirs,
    scan_films,
)
from .translate import Translator, needs_translation


@dataclass
class ScrapedItem:
    source: Path
    video: VideoId
    movie: Movie
    destination: Path
    library: Path
    cover_bytes: int = 0
    translated: list[str] = field(default_factory=list)
    elapsed: float = 0.0


@dataclass
class ScrapeReport:
    pending: int = 0
    processed: int = 0
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    failed: list[tuple[Path, str]] = field(default_factory=list)
    skipped_reason: str = ""

    @property
    def ok(self) -> bool:
        return not self.failed


@dataclass
class AvatarReport:
    total: int = 0
    downloaded: int = 0
    uploaded: int = 0
    failed: int = 0


@dataclass
class StageOutcome:
    name: str
    status: str
    message: str = ""
    metrics: dict = field(default_factory=dict)
    duration: float = 0.0


@dataclass
class PipelineResult:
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


_STAGE_TITLES = {
    "files": "本地文件盘点",
    "scrape": "刮削、翻译与归档",
    "refresh": "刷新媒体库（Emby）",
    "avatars": "头像盘点与补全",
    "localize": "存量库汉化",
    "tidy": "存量库整理",
    "polish": "简介与标题润色",
}

_SCAN_LABELS = {
    "completed": "已完成新一轮扫描",
    "idle": "未触发新扫描（媒体库可能已是最新）",
    "dry-run": "dry-run：跳过刷新",
    "timeout": "等待超时（继续执行）",
}


class Pipeline:
    def __init__(self, settings: Settings, logger: logging.Logger, log_file: Path | None = None) -> None:
        self.settings = settings
        self.logger = logger
        self.log_file = log_file
        self.client = HttpClient(
            proxy=settings.network.proxy or None,
            timeout=settings.network.timeout,
            retries=settings.network.retries,
            interval=settings.network.interval,
        )
        self.translate_client = HttpClient(
            proxy=settings.network.proxy or None,
            timeout=settings.network.timeout,
            retries=settings.network.retries,
            interval=settings.translate.interval,
        )
        self.glossary = Glossary.load(settings.base_dir / ".cache" / "glossary.json")
        self.input_scan = InputScan()
        self.library = LibraryStats()
        self.scrape_report: ScrapeReport | None = None
        self.persons: list[Person] = []
        self._persons_loaded = False
        self.emby: EmbyClient | None = None
        self.emby_library: Library | None = None
        self.inventory: Inventory | None = None
        self.avatar_report: AvatarReport | None = None
        self._library_scanned = False
        self._input_scanned = False
        self.run_dir = settings.log_dir / time.strftime("javflow-%Y%m%d-%H%M%S")
        self._handlers = {
            "files": self._stage_files,
            "scrape": self._stage_scrape,
            "refresh": self._stage_refresh,
            "avatars": self._stage_avatars,
            "localize": self._stage_localize,
            "tidy": self._stage_tidy,
            "polish": self._stage_polish,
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

        from .report import render_console, write_artifacts

        write_artifacts(self, result, started_at)
        print(render_console(self, result, self.log_file))
        self.logger.info("流水线结束：status=%s，exit=%s", result.status, result.exit_code)
        return result

    # ------------------------------------------------------------ files

    def _stage_files(self) -> StageOutcome:
        self._scan_input()
        self.library = scan_library(self.settings.library_dir)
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

    # ------------------------------------------------------------ scrape

    def _stage_scrape(self) -> StageOutcome:
        report = ScrapeReport()
        self.scrape_report = report
        self._scan_input()
        media_files = self.input_scan.files
        report.pending = len(media_files)
        if not media_files:
            report.skipped_reason = "待处理目录没有可整理的影片"
            return StageOutcome(name="scrape", status="skip", message=report.skipped_reason)

        if self.settings.dry_run:
            recognized = [(item.path, identify(item.path)) for item in media_files]
            known = sum(1 for _, video in recognized if video)
            report.skipped_reason = f"dry-run：识别到 {known}/{len(media_files)} 个番号，未执行刮削"
            return StageOutcome(name="scrape", status="skip", message=report.skipped_reason)

        scrapers = self._build_scrapers()
        translator = Translator(
            self.translate_client,
            engine=self.settings.translate.engine,
            target=self.settings.translate.target,
            openai_url=self.settings.translate.openai_url,
            openai_api_key=self.settings.translate.openai_api_key,
            openai_model=self.settings.translate.openai_model,
            local_url=self.settings.translate.local_url,
            local_model=self.settings.translate.local_model,
            glossary=self.glossary,
        )
        status = None
        total = len(media_files)
        for index, media in enumerate(media_files, start=1):
            video = identify(media.path)
            if video is None:
                report.skipped.append((media.path, "无法识别番号"))
                print(render_scrape_failure(index, total, media.path.name, "无法识别番号"))
                continue
            status = LiveStatus(f"刮削 {index}/{total}")
            try:
                item = self._process_one(media.path, video, scrapers, translator, report, status)
            except Exception as exc:  # noqa: BLE001 - 单部失败继续处理其余
                status.close()
                status = None
                self.logger.exception("整理失败：%s", media.path)
                report.failed.append((media.path, str(exc)))
                print(render_scrape_failure(index, total, video.num, str(exc)))
                continue
            status.close()
            status = None
            print(render_scrape_item(index, total, item))
        if status is not None:
            status.close()

        metrics = {
            "pending": report.pending,
            "processed": report.processed,
            "skipped": len(report.skipped),
            "failed": len(report.failed),
        }
        print(f"  整理完成：{report.processed} 个；跳过 {len(report.skipped)} 个；失败 {len(report.failed)} 个")
        for path, reason in report.failed[:5]:
            print(f"    × {path.name}：{reason}")
        for path, reason in report.skipped[:5]:
            print(f"    - {path.name}：{reason}")
        if not report.failed:
            outcome_status = "ok"
        elif report.processed == 0:
            outcome_status = "fail"
        else:
            outcome_status = "warn"
        message = f"完成 {report.processed} 个，失败 {len(report.failed)} 个，跳过 {len(report.skipped)} 个"
        return StageOutcome(name="scrape", status=outcome_status, message=message, metrics=metrics)

    # ------------------------------------------------------------ localize

    def _stage_localize(self) -> StageOutcome:
        if self.settings.translate.engine == "none":
            return StageOutcome(name="localize", status="skip", message="未启用翻译引擎")
        if self.settings.dry_run:
            return StageOutcome(name="localize", status="skip", message="dry-run：跳过存量库汉化")
        translator = Translator(
            self.translate_client,
            engine=self.settings.translate.engine,
            target=self.settings.translate.target,
            openai_url=self.settings.translate.openai_url,
            openai_api_key=self.settings.translate.openai_api_key,
            openai_model=self.settings.translate.openai_model,
            local_url=self.settings.translate.local_url,
            local_model=self.settings.translate.local_model,
            glossary=self.glossary,
        )
        status = LiveStatus("汉化")
        try:
            report = localize(
                self.settings.library_dir,
                translator,
                self.logger,
                backup_root=self.run_dir,
                progress=lambda index, total, name: status.update(f"{index}/{total} {name[:24]}")
                if index % 5 == 0 or index == total
                else None,
                dry_run=self.settings.dry_run,
                workers=self.settings.translate.workers,
            )
        finally:
            status.close()

        print(
            f"  扫描 {report.scanned} 个影片：标题翻译 {report.translated_titles} 个，"
            f"简介翻译 {report.translated_plots} 个，已是中文 {report.skipped} 个，失败 {report.failed} 个"
        )
        if report.backup_dir is not None and not self.settings.dry_run:
            print(f"  原 NFO 备份：{report.backup_dir}")
        for path, reason in report.failures[:5]:
            print(f"    × {path.parent.name}：{reason}")

        metrics = {
            "scanned": report.scanned,
            "titles": report.translated_titles,
            "plots": report.translated_plots,
            "skipped": report.skipped,
            "failed": report.failed,
        }
        if report.failed and not (report.translated_titles or report.translated_plots):
            stage_status = "fail"
        elif report.failed:
            stage_status = "warn"
        else:
            stage_status = "ok"
        message = f"标题 {report.translated_titles} / 简介 {report.translated_plots}，失败 {report.failed}"
        return StageOutcome(name="localize", status=stage_status, message=message, metrics=metrics)

    # ------------------------------------------------------------ tidy

    def _stage_tidy(self) -> StageOutcome:
        library = self.settings.library_dir
        films = scan_films(library)
        if not films:
            return StageOutcome(name="tidy", status="skip", message="媒体库没有可整理的影片")
        orphans = orphan_dirs(library, films)

        cache_dir = self.settings.base_dir / ".cache" / "jav321"
        casts: dict[str, dict] = {}
        for film in films:
            if film.num and film.num not in casts:
                cached = load_cached_cast(cache_dir, film.num)
                if cached is not None:
                    casts[film.num] = cached
        numbers = {film.num for film in films if film.num}
        missing = sorted(numbers - casts.keys())
        if missing and self.settings.dry_run:
            print(f"  dry-run：{len(missing)} 个番号缺演员缓存，未联网抓取")
        elif missing:
            print(f"  抓取演员信息：{len(missing)} 个番号（JAV321）")
            client = HttpClient(
                proxy=self.settings.network.proxy or None,
                timeout=self.settings.network.timeout,
                retries=max(3, self.settings.network.retries),
                interval=max(3.0, self.settings.network.interval),
            )
            status = LiveStatus("演员")
            try:
                casts.update(harvest_casts(
                    films,
                    client,
                    cache_dir,
                    progress=lambda index, total, num: status.update(f"{index}/{total} {num}")
                    if index % 10 == 0 or index == total
                    else None,
                ))
            finally:
                status.close()

        translator = Translator(
            self.translate_client,
            engine=self.settings.translate.engine,
            target=self.settings.translate.target,
            openai_url=self.settings.translate.openai_url,
            openai_api_key=self.settings.translate.openai_api_key,
            openai_model=self.settings.translate.openai_model,
            local_url=self.settings.translate.local_url,
            local_model=self.settings.translate.local_model,
            glossary=self.glossary,
        )
        plan = build_plan(
            library,
            films,
            casts,
            translator,
            max_title=self.settings.organize.max_title,
            translate=self.settings.translate.engine != "none" and not self.settings.dry_run,
        )

        before_dirs = len({film.parent for film in films})
        after_dirs = len({folder_actress(item.actresses) for item in plan.films if item.num})
        before_names = {name for film in films for name in film.actresses}
        after_names = {name for item in plan.films for name in item.actresses}
        found = sum(1 for cast in casts.values() if cast.get("found"))
        reasons: dict[str, int] = {}
        for item in plan.films:
            for reason in item.reasons:
                reasons[reason] = reasons.get(reason, 0) + 1

        print(f"  影片 {len(films)} 部；演员信息命中 {found}/{len(numbers)} 个番号")
        print(f"  待移动 {len(plan.moves)} 部；待重写 NFO {len(plan.rewrites)} 部；"
              f"重复影片 {len(plan.duplicates)} 部；残留目录 {len(orphans)} 个")
        print(f"  演员：{len(before_names)} → {len(after_names)} 位；"
              f"演员目录：{before_dirs} → {after_dirs}")
        if reasons:
            ordered = sorted(reasons.items(), key=lambda item: -item[1])
            print("  处理原因：" + "，".join(f"{name} {count}" for name, count in ordered))

        metrics = {
            "films": len(films),
            "cast_found": found,
            "cast_missing": len(numbers) - found,
            "moves": len(plan.moves),
            "rewrites": len(plan.rewrites),
            "duplicates": len(plan.duplicates),
            "orphans": len(orphans),
            "actress_dirs_before": before_dirs,
            "actress_dirs_after": after_dirs,
        }

        if self.settings.dry_run:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            plan_file = self.run_dir / "tidy-plan.json"
            plan_file.write_text(
                json.dumps(
                    [
                        {
                            "from": item.film.rel,
                            "to": str(item.target.relative_to(library)),
                            "num": item.num,
                            "actresses": item.actresses,
                            "title": item.title,
                            "reasons": item.reasons,
                        }
                        for item in plan.films
                        if item.target is not None
                    ],
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            for item in plan.moves[:10]:
                print(f"    {item.film.rel[:60]} → {item.target.relative_to(library)}")
            print(f"  整理计划：{plan_file}")
            return StageOutcome(
                name="tidy",
                status="skip",
                message=f"dry-run：待移动 {len(plan.moves)} 部，待重写 {len(plan.rewrites)} 部",
                metrics=metrics,
            )

        archive_root = library.parent / f"{library.name}_清理备份"
        status = LiveStatus("整理")
        try:
            report = apply_plan(
                plan,
                library,
                backup_root=self.run_dir,
                archive_root=archive_root,
                progress=lambda index, total, name: status.update(f"{index}/{total} {name}")
                if index % 10 == 0 or index == total
                else None,
            )
        finally:
            status.close()

        manifest = self.run_dir / "tidy-manifest.json"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            json.dumps({"metrics": metrics, "moves": report.manifest}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"  完成：移动 {report.renamed} 部，合并 {report.merged} 部，重写 NFO {report.nfo_written} 部")
        print(f"  归档：重复 {report.archived_duplicates} 部，残留目录 {report.archived_orphans} 个"
              f" → {report.archive_dir}")
        if report.backup_dir is not None:
            print(f"  原 NFO 备份：{report.backup_dir}")
        for name, reason in report.failed[:5]:
            print(f"    × {name[:40]}：{reason}")

        metrics.update({
            "renamed": report.renamed,
            "merged": report.merged,
            "nfo_written": report.nfo_written,
            "archived_duplicates": report.archived_duplicates,
            "archived_orphans": report.archived_orphans,
            "failed": len(report.failed),
        })
        stage_status = "warn" if report.failed else "ok"
        message = (f"移动 {report.renamed + report.merged} 部，目录 {before_dirs} → {after_dirs}，"
                   f"归档残留 {report.archived_orphans} 个")
        self._library_scanned = False
        return StageOutcome(name="tidy", status=stage_status, message=message, metrics=metrics)

    # ------------------------------------------------------------ polish

    def _stage_polish(self) -> StageOutcome:
        library = self.settings.library_dir
        translator = Translator(
            self.translate_client,
            engine=self.settings.translate.engine,
            target=self.settings.translate.target,
            openai_url=self.settings.translate.openai_url,
            openai_api_key=self.settings.translate.openai_api_key,
            openai_model=self.settings.translate.openai_model,
            local_url=self.settings.translate.local_url,
            local_model=self.settings.translate.local_model,
            glossary=self.glossary,
        )
        client = HttpClient(
            proxy=self.settings.network.proxy or None,
            timeout=self.settings.network.timeout,
            retries=max(2, self.settings.network.retries),
            interval=max(2.5, self.settings.network.interval),
        )
        status = None if self.settings.dry_run else LiveStatus("润色")
        try:
            report = polish(
                library,
                client,
                translator,
                backup_root=self.run_dir,
                dry_run=self.settings.dry_run,
                progress=(None if status is None else
                          lambda index, total, num: status.update(f"{index}/{total} {num}")),
            )
        finally:
            if status is not None:
                status.close()

        print(f"  扫描 {report.scanned} 部：抓错的简介 {report.junk_plots} 部，缺简介 {report.empty_plots} 部")
        if not self.settings.dry_run:
            print(f"  重抓后：补上简介 {report.fixed_plots} 部，清空无简介 {report.cleared_plots} 部，"
                  f"修正标题 {report.fixed_titles} 部")
            if report.backup_dir is not None:
                print(f"  原 NFO 备份：{report.backup_dir}")
        for name, reason in report.failed[:5]:
            print(f"    × {name}：{reason}")

        metrics = {
            "scanned": report.scanned,
            "junk_plots": report.junk_plots,
            "empty_plots": report.empty_plots,
            "fixed_plots": report.fixed_plots,
            "cleared_plots": report.cleared_plots,
            "fixed_titles": report.fixed_titles,
            "failed": len(report.failed),
        }
        if self.settings.dry_run:
            return StageOutcome(
                name="polish",
                status="skip",
                message=f"dry-run：待处理 {report.junk_plots + report.empty_plots} 部",
                metrics=metrics,
            )
        if report.failed and not (report.fixed_plots or report.cleared_plots):
            stage_status = "fail"
        elif report.failed:
            stage_status = "warn"
        else:
            stage_status = "ok"
        message = f"补上简介 {report.fixed_plots}，清空 {report.cleared_plots}，修正标题 {report.fixed_titles}"
        self._library_scanned = False
        return StageOutcome(name="polish", status=stage_status, message=message, metrics=metrics)

    def _scan_input(self) -> None:
        if not self._input_scanned:
            self.input_scan = scan_input(
                self.settings.input_dir, minimum_size=self.settings.scraper.min_size_bytes
            )
            self._input_scanned = True

    def _build_scrapers(self) -> list[Scraper]:
        available = {"javdb": JavDbScraper(), "jav321": Jav321Scraper(), "fanza": FanzaScraper()}
        scrapers: list[Scraper] = []
        for site in self.settings.scraper.sites:
            scraper = available.get(site)
            if scraper is None:
                self.logger.warning("未知站点，已忽略：%s", site)
                continue
            scrapers.append(scraper)
        if not scrapers:
            raise RuntimeError("没有可用的刮削站点，请检查 scraper.sites")
        return scrapers

    def _process_one(
        self,
        source: Path,
        video: VideoId,
        scrapers: list[Scraper],
        translator: Translator,
        report: ScrapeReport,
        status: "LiveStatus | None" = None,
    ) -> ScrapedItem:
        started = time.monotonic()
        try:
            added = source.stat().st_ctime
        except OSError:
            added = 0.0
        if added and not video.added_at:
            video = replace(video, added_at=added)
        if status:
            status.update(f"{video.num} 抓取元数据")
        movie = scrape(self.client, video, scrapers)
        if movie is None:
            raise RuntimeError("所有站点均未获取到影片信息")
        translated: list[str] = []
        if movie.title and needs_translation(movie.title):
            if status:
                status.update(f"{video.num} 翻译标题")
            movie.title = translator.translate(movie.title, names=movie.actresses)
            translated.append("标题")
        if movie.plot and needs_translation(movie.plot):
            if status:
                status.update(f"{video.num} 翻译简介")
            movie.plot = translator.translate(movie.plot, names=movie.actresses)
            translated.append("简介")
        if not movie.plot:
            self.logger.info("%s 没有简介", video.num)
        movie.title = strip_actress_suffix(movie.title, movie.actresses)

        if status:
            status.update(f"{video.num} 下载封面")
        cover_bytes = None
        for url in (movie.fanart_url, movie.cover_url):
            if not url:
                continue
            try:
                cover_bytes = self.client.get_bytes(url)
                break
            except Exception as exc:  # noqa: BLE001 - 换下一个封面地址
                self.logger.warning("下载封面失败 %s：%s", url, exc)
        if cover_bytes is None:
            raise RuntimeError("封面下载失败")

        destination = target_dir(
            movie, self.settings.library_dir, self.settings.organize.folder_pattern,
            max_title=self.settings.organize.max_title,
        )
        if status:
            status.update(f"{video.num} 写 NFO 与封面")
        destination.mkdir(parents=True, exist_ok=True)
        write_nfo(movie, destination / "movie.nfo")
        save_images(cover_bytes, destination, crop_bias=self.settings.organize.crop_bias)
        if status:
            status.update(f"{video.num} 移动文件")
        move_video(source, destination, movie.num)
        report.processed += 1
        self.logger.info("整理完成：%s -> %s", source.name, destination)
        return ScrapedItem(
            source=source,
            video=video,
            movie=movie,
            destination=destination,
            library=self.settings.library_dir,
            cover_bytes=len(cover_bytes),
            translated=translated,
            elapsed=time.monotonic() - started,
        )

    # ------------------------------------------------------------ refresh

    def _emby(self) -> EmbyClient:
        if self.emby is None:
            if not self.settings.emby.host or not self.settings.emby.api_key:
                raise EmbyError("未配置 emby.host / emby.api_key")
            self.emby = EmbyClient(self.settings.emby.host, self.settings.emby.api_key)
        return self.emby

    def _stage_refresh(self) -> StageOutcome:
        client = self._emby()
        library = client.find_library(self.settings.library_dir)
        self.emby_library = library
        print(f"  媒体库：{library.name}（{library.id}）")
        scan_result = "dry-run"
        if not self.settings.dry_run:
            scan_result = client.wait_refresh(
                timeout=self.settings.emby.refresh_timeout, grace=self.settings.emby.refresh_grace
            )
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
        return StageOutcome(
            name="refresh", status=status, message=f"{len(people)} 人（{with_image} 人有头像）", metrics=metrics
        )

    # ------------------------------------------------------------ avatars

    def _ensure_library(self) -> None:
        if not self._library_scanned:
            self.library = scan_library(self.settings.library_dir)
            self._library_scanned = True

    def _stage_avatars(self) -> StageOutcome:
        if self.scrape_report is not None and self.scrape_report.processed:
            self.library = scan_library(self.settings.library_dir)
            self._library_scanned = True
        self._ensure_library()

        try:
            client = self._emby()
            library = self.emby_library or client.find_library(self.settings.library_dir)
            self.emby_library = library
            self.persons = client.persons(library.id)
            self._persons_loaded = True
        except EmbyError as exc:
            print(f"  ! 无法连接 Emby，仅使用本地头像来源：{exc}")
            self.logger.warning("无法连接 Emby：%s", exc)
            self._persons_loaded = False

        store = AvatarStore(
            local_dir=self.settings.avatars.local_dir,
            cache_dir=self.settings.avatars.cache_dir,
            repository=self.settings.avatars.repository,
            prefer_ai=self.settings.avatars.prefer_ai,
        )
        store.repo_map(self.client)
        inventory = build_inventory(
            self.library.actresses, self.persons if self._persons_loaded else None, store
        )
        self.inventory = inventory
        print(f"  演员：{inventory.total} 位；状态：{inventory.summary()}")
        if store.repo_map():
            print(f"  仓库索引：{len(store.repo_map())} 条")

        report = AvatarReport(total=inventory.total)
        self.avatar_report = report
        status = "ok"
        message = f"{inventory.total} 位演员，待补全 {len(inventory.actionable)} 位"
        if not self._persons_loaded:
            status = "warn"
            message += "（Emby 不可用，仅本地盘点）"
        elif not self.settings.dry_run:
            status, message = self._complete_avatars(inventory, store, client, report)

        return StageOutcome(
            name="avatars",
            status=status,
            message=message,
            metrics={
                "actresses": inventory.total,
                "imported": inventory.counts.get("imported", 0),
                "actionable": len(inventory.actionable),
                "missing": len(inventory.missing),
                "downloaded": report.downloaded,
                "uploaded": report.uploaded,
                "failed": report.failed,
            },
        )

    def _complete_avatars(
        self, inventory: Inventory, store: AvatarStore, client: EmbyClient, report: AvatarReport
    ) -> tuple[str, str]:
        targets = [entry for entry in inventory.actionable if entry.person_id]
        if not targets:
            return "ok", f"{inventory.total} 位演员，无待补全头像"
        status = LiveStatus("头像")
        try:
            for index, entry in enumerate(targets, start=1):
                status.update(f"{entry.name}（{index}/{len(targets)}）")
                hit = store.ensure_avatar(self.client, entry.name)
                if hit is None:
                    report.failed += 1
                    continue
                if hit.source == "repo":
                    report.downloaded += 1
                try:
                    client.upload_person_image(entry.person_id or "", hit.data)
                    report.uploaded += 1
                except EmbyError as exc:
                    self.logger.warning("上传头像失败 %s：%s", entry.name, exc)
                    report.failed += 1
        finally:
            status.close()

        if self.emby_library:
            self.persons = client.persons(self.emby_library.id)
        inventory = build_inventory(self.library.actresses, self.persons, store)
        self.inventory = inventory
        print(
            f"  完成：下载 {report.downloaded} 枚，上传 {report.uploaded} 枚，失败 {report.failed} 枚；"
            f"待补全 {len(inventory.actionable)} 位"
        )
        state = "ok" if not inventory.actionable else "warn"
        return state, f"{inventory.total} 位演员，已导入 {inventory.counts.get('imported', 0)} 位"


def run_pipeline(settings: Settings, logger: logging.Logger, log_file: Path | None = None) -> PipelineResult:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return Pipeline(settings, logger, log_file).run()
