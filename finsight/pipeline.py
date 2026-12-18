"""One command for the whole pipeline, with a run manifest and resume.

    python -m finsight.pipeline                     # every stage
    python -m finsight.pipeline --stages build      # no database needed
    python -m finsight.pipeline --from kpis         # rerun from P4 onwards
    python -m finsight.pipeline --resume <run_id>   # continue a failed run

Stages run in a fixed order. Each finished stage is recorded in ``data/runs/<run_id>/manifest.json``
with its duration, row counts and the SHA-256 of every file it wrote, together with a fingerprint of
the SEC input folders, the git commit and the configuration (the database password is never
written). A resumed run skips a stage only if it succeeded before, the SEC input fingerprint is
unchanged, and its output files still have the recorded hashes.

The legacy per-stage modules (``finsight.p2`` ... ``finsight.p6``) keep working unchanged.
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import make_url
from sqlalchemy.engine import Engine

from finsight.ingestion.sec_loader import get_quarter_directories
from finsight.io import atomic_write_text, file_sha256
from finsight.logging_config import configure_logging
from finsight.settings import Settings, get_settings

LOGGER = logging.getLogger("finsight.pipeline")
STAGES = ("build", "load", "views", "kpis", "quality", "ai_era")
SEC_INPUT_FILES = ("sub.txt", "num.txt", "pre.txt", "tag.txt")


class StageFailed(RuntimeError):
    pass


@dataclass
class RunContext:
    settings: Settings
    run_dir: Path
    max_delete_fraction: float = 0.10
    _engine: Engine | None = None
    dataset: Any = None  # handed from build to load within one process

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            from finsight.database import create_configured_engine

            self._engine = create_configured_engine(self.settings)
        return self._engine

    def close(self) -> None:
        if self._engine is not None:
            self._engine.dispose()


@dataclass
class StageResult:
    metrics: dict[str, Any] = field(default_factory=dict)
    outputs: list[Path] = field(default_factory=list)


# --------------------------------------------------------------------------- stages


def stage_build(ctx: RunContext) -> StageResult:
    from finsight.standardization.dataset import build_financial_dataset, write_financial_dataset

    dataset = build_financial_dataset(ctx.settings.sec_root, ctx.settings.companies)
    write_financial_dataset(dataset, ctx.settings.processed_dir)
    ctx.dataset = dataset
    methods = dataset.facts["calculation_method"].value_counts().sort_index().to_dict()
    return StageResult(
        {
            "companies": len(dataset.companies),
            "facts": len(dataset.facts),
            "normalization_warnings": len(dataset.warnings),
            "facts_by_method": {str(k): int(v) for k, v in methods.items()},
        },
        [
            ctx.settings.processed_dir / name
            for name in ("financial_facts.csv", "normalization_warnings.csv", "companies.csv")
        ],
    )


def stage_load(ctx: RunContext) -> StageResult:
    from finsight.database import load_financial_data, validate_database_values
    from finsight.standardization.contract import require_dataset_contract
    from finsight.standardization.dataset import read_financial_dataset

    dataset = ctx.dataset if ctx.dataset is not None else read_financial_dataset(ctx.settings.processed_dir)
    require_dataset_contract(dataset.facts, dataset.companies, ctx.settings.companies)
    report = load_financial_data(
        ctx.engine, dataset.facts, dataset.companies, max_delete_fraction=ctx.max_delete_fraction
    )
    mismatches = validate_database_values(ctx.engine, dataset.facts)
    if mismatches:
        raise StageFailed(f"{len(mismatches)} database values differ from the dataset, e.g. {mismatches[:3]}")
    return StageResult({**vars(report), "database_value_mismatches": 0})


def stage_views(ctx: RunContext) -> StageResult:
    from finsight.p3_sql import apply_analytics_views

    return StageResult({"views": len(apply_analytics_views(ctx.engine))})


def stage_kpis(ctx: RunContext) -> StageResult:
    from finsight.analytics.kpi_analysis import build_kpi_outputs, load_p3_views, write_kpi_outputs

    outputs = build_kpi_outputs(load_p3_views(ctx.engine))
    write_kpi_outputs(outputs, ctx.settings.analytics_dir)
    return StageResult(
        {f"rows.{name}": len(frame) for name, frame in outputs.tables.items()},
        [ctx.settings.analytics_dir / f"{name}.csv" for name in outputs.tables],
    )


def stage_quality(ctx: RunContext) -> StageResult:
    from finsight.quality.data_quality import run_pipeline_audit

    report = run_pipeline_audit(ctx.engine, ctx.settings.sec_root, ctx.settings.analytics_dir, ctx.settings.companies)
    report.write(ctx.settings.quality_dir)
    counts = report.counts()
    result = StageResult(
        {"overall_status": report.overall_status(), **{f"findings.{k}": v for k, v in counts.items()}},
        sorted(path for path in ctx.settings.quality_dir.glob("*") if path.suffix in {".csv", ".json"}),
    )
    if counts["FAILURE"]:
        failed = [f.check for f in report.findings if f.category == "FAILURE"]
        raise StageFailed(f"data-quality audit failed: {failed}")
    return result


def stage_ai_era(ctx: RunContext) -> StageResult:
    from finsight.analytics.ai_era import build_ai_era_outputs, load_p4_inputs, write_ai_era_outputs

    outputs = build_ai_era_outputs(load_p4_inputs(ctx.settings.analytics_dir))
    write_ai_era_outputs(outputs, ctx.settings.analytics_dir)
    return StageResult(
        {f"rows.{name}": len(frame) for name, frame in outputs.tables.items()},
        [ctx.settings.analytics_dir / f"{name}.csv" for name in outputs.tables],
    )


STAGE_FUNCTIONS: Mapping[str, Callable[[RunContext], StageResult]] = {
    "build": stage_build,
    "load": stage_load,
    "views": stage_views,
    "kpis": stage_kpis,
    "quality": stage_quality,
    "ai_era": stage_ai_era,
}


# --------------------------------------------------------------------------- manifest


def sec_input_fingerprint(sec_root: Path) -> dict[str, Any]:
    """Size and modification time of every SEC input file: cheap, and changes when a folder is replaced."""
    folders = {}
    for quarter_dir in get_quarter_directories(sec_root):
        files = {}
        for name in SEC_INPUT_FILES:
            path = quarter_dir / name
            if path.exists():
                stat = path.stat()
                files[name] = {"bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        folders[quarter_dir.name] = files
    return folders


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True, cwd=Path(__file__).resolve().parents[1]
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _redacted_database(settings: Settings) -> str | None:
    if settings.database_url is None:
        return None
    return make_url(settings.database_url).render_as_string(hide_password=True)


def _relative(path: Path, settings: Settings) -> str:
    try:
        return path.resolve().relative_to(settings.data_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def new_manifest(run_id: str, settings: Settings, stages: list[str]) -> dict[str, Any]:
    import pandas
    import sqlalchemy

    return {
        "run_id": run_id,
        "status": "running",
        "started_at": _now(),
        "finished_at": None,
        "requested_stages": stages,
        "code": {"git_commit": _git("rev-parse", "HEAD"), "git_dirty": bool(_git("status", "--porcelain"))},
        "runtime": {
            "python": platform.python_version(),
            "pandas": pandas.__version__,
            "sqlalchemy": sqlalchemy.__version__,
        },
        "config": {
            "sec_root": str(settings.sec_root),
            "data_dir": str(settings.data_dir),
            "companies_file": str(settings.companies_file),
            "company_count": len(settings.companies),
            "database": _redacted_database(settings),
        },
        "sec_inputs": sec_input_fingerprint(settings.sec_root),
        "stages": {},
    }


def write_manifest(manifest: dict[str, Any], run_dir: Path) -> None:
    atomic_write_text(json.dumps(manifest, indent=2, sort_keys=False, default=str) + "\n", run_dir / "manifest.json")


def can_skip(previous: dict[str, Any] | None, stage: str, current_inputs: dict[str, Any], settings: Settings) -> bool:
    if not previous or previous.get("sec_inputs") != current_inputs:
        return False
    record = previous.get("stages", {}).get(stage)
    if not record or record.get("status") != "succeeded":
        return False
    for relative, digest in record.get("outputs", {}).items():
        path = settings.data_dir / relative
        if not path.exists() or file_sha256(path) != digest:
            return False
    return True


# --------------------------------------------------------------------------- runner


def run_pipeline(
    settings: Settings,
    stages: list[str],
    *,
    resume_run_id: str | None = None,
    max_delete_fraction: float = 0.10,
) -> dict[str, Any]:
    previous = None
    if resume_run_id:
        manifest_path = settings.runs_dir / resume_run_id / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"No manifest for run {resume_run_id} at {manifest_path}")
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        run_id = resume_run_id
    else:
        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]

    run_dir = settings.runs_dir / run_id
    manifest = new_manifest(run_id, settings, stages)
    if previous:
        manifest["resumed_from"] = {"started_at": previous.get("started_at"), "status": previous.get("status")}
    ctx = RunContext(settings, run_dir, max_delete_fraction)
    write_manifest(manifest, run_dir)
    LOGGER.info("pipeline started", extra={"run_id": run_id, "stages": ",".join(stages)})

    try:
        for stage in stages:
            if can_skip(previous, stage, manifest["sec_inputs"], settings):
                manifest["stages"][stage] = {**previous["stages"][stage], "status": "succeeded", "skipped": True}
                LOGGER.info("stage skipped (unchanged since previous run)", extra={"stage": stage})
                write_manifest(manifest, run_dir)
                continue
            started = time.perf_counter()
            record: dict[str, Any] = {"status": "running", "started_at": _now()}
            manifest["stages"][stage] = record
            write_manifest(manifest, run_dir)
            LOGGER.info("stage started", extra={"stage": stage})
            try:
                result = STAGE_FUNCTIONS[stage](ctx)
            except Exception as error:
                record.update(
                    status="failed",
                    duration_s=round(time.perf_counter() - started, 3),
                    error=f"{type(error).__name__}: {error}",
                )
                manifest.update(status="failed", finished_at=_now())
                write_manifest(manifest, run_dir)
                LOGGER.error(
                    "stage failed",
                    extra={"stage": stage, "duration_s": record["duration_s"], "error": record["error"]},
                )
                raise
            record.update(
                status="succeeded",
                duration_s=round(time.perf_counter() - started, 3),
                metrics=result.metrics,
                outputs={_relative(path, settings): file_sha256(path) for path in result.outputs},
            )
            write_manifest(manifest, run_dir)
            LOGGER.info("stage finished", extra={"stage": stage, "duration_s": record["duration_s"]})
        manifest.update(status="succeeded", finished_at=_now())
        write_manifest(manifest, run_dir)
        LOGGER.info("pipeline finished", extra={"run_id": run_id, "manifest": str(run_dir / "manifest.json")})
        return manifest
    finally:
        ctx.close()


def select_stages(only: str | None, start: str | None) -> list[str]:
    if only and start:
        raise ValueError("use either --stages or --from, not both")
    if only:
        chosen = [name.strip() for name in only.split(",") if name.strip()]
        unknown = sorted(set(chosen) - set(STAGES))
        if unknown:
            raise ValueError(f"unknown stage(s) {unknown}; choose from {list(STAGES)}")
        return [stage for stage in STAGES if stage in chosen]
    if start:
        if start not in STAGES:
            raise ValueError(f"unknown stage {start!r}; choose from {list(STAGES)}")
        return list(STAGES[STAGES.index(start) :])
    return list(STAGES)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run the FinSight pipeline: " + " -> ".join(STAGES))
    parser.add_argument("--stages", help="comma-separated subset of stages to run")
    parser.add_argument("--from", dest="start", help="run this stage and every later one")
    parser.add_argument("--resume", metavar="RUN_ID", help="continue a previous run, skipping unchanged stages")
    parser.add_argument("--sec-root", type=Path, help="folder holding SEC quarter folders (overrides settings)")
    parser.add_argument("--data-dir", type=Path, help="artifact folder (overrides settings)")
    parser.add_argument(
        "--max-delete-fraction",
        type=float,
        default=0.10,
        help="abort the load if it would delete more than this share of existing facts (default 0.10)",
    )
    args = parser.parse_args(argv)
    configure_logging(settings.log_format, settings.log_level)
    try:
        stages = select_stages(args.stages, args.start)
    except ValueError as error:
        parser.error(str(error))
    if args.sec_root:
        settings = replace(settings, sec_root=args.sec_root.resolve())
    if args.data_dir:
        settings = replace(settings, data_dir=args.data_dir.resolve())
    try:
        manifest = run_pipeline(
            settings, stages, resume_run_id=args.resume, max_delete_fraction=args.max_delete_fraction
        )
    except Exception as error:
        LOGGER.error("pipeline failed", extra={"error": f"{type(error).__name__}: {error}"})
        return 1
    print(json.dumps({"run_id": manifest["run_id"], "status": manifest["status"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
