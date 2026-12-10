"""汇总输出：控制台摘要与 JSON 结果文件。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__

if TYPE_CHECKING:  # 仅类型检查，避免与 pipeline 循环导入
    from .pipeline import Pipeline, PipelineResult


def _stage_dict(result: "PipelineResult") -> list[dict]:
    return [
        {
            "name": stage.name,
            "status": stage.status,
            "message": stage.message,
            "metrics": stage.metrics,
            "duration": round(stage.duration, 2),
        }
        for stage in result.stages
    ]


def write_artifacts(pipeline: "Pipeline", result: "PipelineResult", started_at: str) -> Path:
    run_dir = pipeline.run_dir
    run_dir.mkdir(parents=True, exist_ok=True)

    files_payload = {
        "input_dir": str(pipeline.settings.input_dir),
        "input_files": [
            {"path": str(item.path), "size": item.size} for item in pipeline.input_scan.files
        ],
        "library_dir": str(pipeline.settings.library_dir),
        "library_films": pipeline.library.films,
        "actresses": pipeline.library.actresses,
        "missing_nfo_count": pipeline.library.missing_nfo_dirs,
        "orphan_nfo_count": pipeline.library.orphan_nfo_dirs,
    }
    (run_dir / "files.json").write_text(
        json.dumps(files_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if pipeline.scrape_report is not None:
        scrape = pipeline.scrape_report
        payload = {
            "pending": scrape.pending,
            "processed": scrape.processed,
            "skipped": [{"path": str(path), "reason": reason} for path, reason in scrape.skipped],
            "failed": [{"path": str(path), "reason": reason} for path, reason in scrape.failed],
        }
        (run_dir / "scrape.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if pipeline.inventory is not None:
        inventory = pipeline.inventory
        payload = {
            "counts": inventory.counts,
            "total": inventory.total,
            "entries": [
                {
                    "name": entry.name,
                    "movies": entry.movies,
                    "status": entry.status,
                    "person_id": entry.person_id,
                }
                for entry in inventory.entries
            ],
        }
        (run_dir / "avatars.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    summary = {
        "version": __version__,
        "started_at": started_at,
        "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "dry_run": pipeline.settings.dry_run,
        "status": result.status,
        "exit_code": result.exit_code,
        "stages": _stage_dict(result),
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return run_dir


def render_console(pipeline: "Pipeline", result: "PipelineResult", log_file: Path | None = None) -> str:
    lines: list[str] = ["", "==== 汇总 ===="]
    if pipeline.library.films or pipeline.input_scan.files:
        lines.append(
            f"本地文件：待整理 {len(pipeline.input_scan.files)} 个；"
            f"媒体库 {pipeline.library.films} 部 / {pipeline.library.actress_count} 位演员"
        )
    if pipeline.scrape_report is not None and pipeline.scrape_report.pending:
        scrape = pipeline.scrape_report
        lines.append(
            f"刮削归档：完成 {scrape.processed} 个，失败 {len(scrape.failed)} 个，"
            f"跳过 {len(scrape.skipped)} 个"
        )
    if pipeline.persons:
        with_image = sum(1 for person in pipeline.persons if person.has_image)
        lines.append(f"媒体库人员：{len(pipeline.persons)} 人，其中 {with_image} 人有头像")
    if pipeline.inventory is not None:
        line = f"头像：{pipeline.inventory.summary()}"
        if pipeline.avatar_report is not None and not pipeline.settings.dry_run:
            line += (
                f"；本次下载 {pipeline.avatar_report.downloaded} 枚，"
                f"上传 {pipeline.avatar_report.uploaded} 枚"
            )
        lines.append(line)

    total = sum(stage.duration for stage in result.stages)
    lines.append(f"耗时：{_fmt(total)}；结果：{'成功' if result.exit_code == 0 else '有失败阶段'}")
    if log_file is not None:
        lines.append(f"日志：{log_file}")
    lines.append(f"结果目录：{pipeline.run_dir}")
    return "\n".join(lines)


def _fmt(seconds: float) -> str:
    total = int(seconds)
    minutes, secs = divmod(total, 60)
    return f"{minutes}分{secs}秒" if minutes else f"{secs}秒"
