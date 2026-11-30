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
    """把本次运行的清单与汇总写入 ``logs/javflow-<时间戳>/``。"""
    run_dir = pipeline.run_dir
    run_dir.mkdir(parents=True, exist_ok=True)

    files_payload = {
        "input_dir": str(pipeline.settings.javsp.input_dir),
        "input_files": [
            {"path": str(item.path), "size": item.size} for item in pipeline.input_scan.files
        ],
        "library_dir": str(pipeline.settings.javsp.library_dir),
        "library_films": pipeline.library.films,
        "actresses": pipeline.library.actresses,
        "missing_nfo_dirs": [str(path) for path in pipeline.library.missing_nfo_samples],
        "missing_nfo_count": pipeline.library.missing_nfo_dirs,
        "orphan_nfo_count": pipeline.library.orphan_nfo_dirs,
    }
    (run_dir / "files.json").write_text(
        json.dumps(files_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if pipeline.inventory is not None:
        inventory = pipeline.inventory
        avatars_payload = {
            "counts": inventory.counts,
            "total": inventory.total,
            "repository_available": inventory.repository_available,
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
            json.dumps(avatars_payload, ensure_ascii=False, indent=2), encoding="utf-8"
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
    summary_path = run_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return run_dir


def render_console(pipeline: "Pipeline", result: "PipelineResult", log_file: Path | None = None) -> str:
    """渲染末尾的中文摘要。"""
    lines: list[str] = ["", "==== 汇总 ===="]
    if pipeline.library_scanned:
        scan = pipeline.input_scan
        library = pipeline.library
        lines.append(
            f"本地文件：待整理 {len(scan.files)} 个；"
            f"媒体库 {library.films} 部 / {library.actress_count} 位演员"
        )

    if pipeline.scrape is not None:
        scrape = pipeline.scrape
        if scrape.skipped:
            lines.append(f"刮削整理：{scrape.skipped}")
        else:
            lines.append(f"刮削整理：完成 {scrape.processed} 个，失败 {len(scrape.failed)} 个")
    if pipeline.persons:
        with_image = sum(1 for person in pipeline.persons if person.has_image)
        lines.append(f"媒体库人员：{len(pipeline.persons)} 人，其中 {with_image} 人有头像")
    if pipeline.inventory is not None:
        inventory = pipeline.inventory
        line = f"头像：{inventory.summary()}"
        if pipeline.gfriends is not None and pipeline.gfriends.executed:
            line += f"；本次导入 {pipeline.gfriends.imported} 枚"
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
