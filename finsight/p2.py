from __future__ import annotations

import argparse
from pathlib import Path

from finsight.database import (
    create_configured_engine,
    load_financial_data,
    validate_database_values,
)
from finsight.standardization.dataset import build_financial_dataset, write_financial_dataset


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and load the standardized SEC quarterly dataset")
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "processed")
    parser.add_argument("--build-only", action="store_true", help="Write normalized CSV artifacts without connecting to PostgreSQL")
    args = parser.parse_args()

    result = build_financial_dataset(args.data_root)
    write_financial_dataset(result, args.output_dir)
    print(f"companies={len(result.companies)} normalized_facts={len(result.facts)} warnings={len(result.warnings)}")
    print(f"outputs={args.output_dir.resolve()}")

    if args.build_only:
        return

    engine = create_configured_engine()
    report = load_financial_data(engine, result.facts, result.companies)
    mismatches = validate_database_values(engine, result.facts)
    engine.dispose()
    print(f"database_load={report}")
    print(f"database_value_mismatches={len(mismatches)}")
    if mismatches:
        raise RuntimeError(f"Database values differ from normalized dataset: {mismatches[:5]}")


if __name__ == "__main__":
    main()