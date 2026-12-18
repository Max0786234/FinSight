from __future__ import annotations

from finsight.database import create_configured_engine
from finsight.quality.data_quality import run_pipeline_audit
from finsight.settings import get_settings


def main() -> None:
    settings = get_settings()
    engine = create_configured_engine(settings)
    try:
        report = run_pipeline_audit(engine, settings.sec_root, settings.analytics_dir, settings.companies)
    finally:
        engine.dispose()

    output_dir = settings.quality_dir
    report.write(output_dir)
    print(f"overall_status={report.overall_status()}")
    print(f"findings={report.counts()}")
    print(f"report_dir={output_dir}")
    if report.counts()["FAILURE"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
