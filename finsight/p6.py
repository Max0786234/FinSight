from __future__ import annotations

from pathlib import Path

from finsight.analytics.ai_era import (
    AI_ERA_END,
    AI_ERA_START,
    build_ai_era_outputs,
    load_p4_inputs,
    write_ai_era_outputs,
)


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    analytics_dir = ROOT / "data" / "analytics"
    inputs = load_p4_inputs(analytics_dir)
    outputs = build_ai_era_outputs(inputs)
    write_ai_era_outputs(outputs, analytics_dir)

    print(f"observation_window={AI_ERA_START.isoformat()}..{AI_ERA_END.isoformat()}")
    print("source=P4 company_kpi_observations.csv, company_period_kpis.csv")
    for name, frame in outputs.tables.items():
        print(f"{name}={len(frame)}")
    print(f"companies={outputs.tables['ai_era_company_trajectories']['cik'].nunique()}")
    print(f"output_dir={analytics_dir}")


if __name__ == "__main__":
    main()