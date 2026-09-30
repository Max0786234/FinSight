from __future__ import annotations

from pathlib import Path

from finsight.database import create_configured_engine
from finsight.quality.data_quality import run_pipeline_audit


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    engine = create_configured_engine()
    try:
        report = run_pipeline_audit(engine, ROOT, ROOT / "data" / "analytics")
    finally:
        engine.dispose()

    output_dir = ROOT / "data" / "quality"
    report.write(output_dir)
    print(f"overall_status={report.overall_status()}")
    print(f"findings={report.counts()}")
    print(f"report_dir={output_dir}")
    if report.counts()["FAILURE"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()