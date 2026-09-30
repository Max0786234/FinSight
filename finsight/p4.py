from __future__ import annotations

from pathlib import Path

from finsight.analytics.kpi_analysis import (
    build_kpi_outputs,
    load_p3_views,
    write_kpi_outputs,
)
from finsight.database import create_configured_engine


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    engine = create_configured_engine()
    try:
        inputs = load_p3_views(engine)
    finally:
        engine.dispose()

    outputs = build_kpi_outputs(inputs)
    output_dir = ROOT / "data" / "analytics"
    write_kpi_outputs(outputs, output_dir)
    print(f"p3_input_views={len(inputs)}")
    print(f"p4_outputs={len(outputs.tables)}")
    for name, frame in outputs.tables.items():
        print(f"{name}={len(frame)}")
    print(f"output_dir={output_dir}")


if __name__ == "__main__":
    main()