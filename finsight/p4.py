from __future__ import annotations

from finsight.analytics.kpi_analysis import (
    build_kpi_outputs,
    load_p3_views,
    write_kpi_outputs,
)
from finsight.database import create_configured_engine
from finsight.settings import get_settings


def main() -> None:
    settings = get_settings()
    engine = create_configured_engine(settings)
    try:
        inputs = load_p3_views(engine)
    finally:
        engine.dispose()

    outputs = build_kpi_outputs(inputs)
    output_dir = settings.analytics_dir
    write_kpi_outputs(outputs, output_dir)
    print(f"p3_input_views={len(inputs)}")
    print(f"p4_outputs={len(outputs.tables)}")
    for name, frame in outputs.tables.items():
        print(f"{name}={len(frame)}")
    print(f"output_dir={output_dir}")


if __name__ == "__main__":
    main()
