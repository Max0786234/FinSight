from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pandas as pd

SEC_DATASET_DESCRIPTIONS = {
    "SUB": {
        "key": "adsh",
        "description": "Submission metadata, one row per submitted filing.",
        "columns": [
            "adsh",
            "cik",
            "name",
            "sic",
            "countryba",
            "stprba",
            "cityba",
            "zipba",
            "form",
            "period",
            "fy",
            "fp",
            "filed",
            "accepted",
            "instance",
        ],
    },
    "NUM": {
        "key": "adsh, tag, version, ddate, qtrs, uom",
        "description": "Numeric facts keyed by filing, concept tag, and period.",
        "columns": ["adsh", "tag", "version", "ddate", "qtrs", "uom", "value"],
    },
    "TAG": {
        "key": "tag",
        "description": "Tag definitions, labels, taxonomy metadata, and documentation.",
        "columns": ["tag", "version", "custom", "abstract", "datatype", "iord", "crdr", "tlabel", "doc"],
    },
    "PRE": {
        "key": "adsh, report, line, stmt, tag",
        "description": "Presentation relationships linking tags to statements and line ordering.",
        "columns": ["adsh", "report", "line", "stmt", "inpth", "rfile", "tag", "version", "plabel", "negating"],
    },
}


def describe_xbrl_relationships() -> dict[str, dict[str, str]]:
    """Return the official SEC relationship summary for the raw XBRL tables."""
    return SEC_DATASET_DESCRIPTIONS


def load_sec_table(path: str | Path, nrows: int | None = None) -> pd.DataFrame:
    """Read a tab-delimited SEC text file into a pandas DataFrame.

    The SEC raw files are not CSVs; they are flattened tab-delimited TXT exports
    with a header row. This helper loads them directly and keeps the original
    field names intact so the later standardization layer can map concepts.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"SEC file not found: {file_path}")

    return pd.read_csv(
        file_path,
        sep="\t",
        engine="c",
        low_memory=False,
        nrows=nrows,
    )


def get_quarter_directories(root: str | Path) -> list[Path]:
    """Return quarter directories under a workspace root in chronological order."""
    base = Path(root)
    if not base.exists():
        return []
    return sorted([p for p in base.iterdir() if p.is_dir() and p.name.startswith("20") and "q" in p.name.lower()])


def select_companies(frame: pd.DataFrame, ciks: Iterable[str | int]) -> pd.DataFrame:
    """Filter a DataFrame to selected CIK values while preserving the original data."""
    if frame.empty:
        return frame.copy()

    values = {str(cik).strip() for cik in ciks if str(cik).strip()}
    if not values:
        return frame.copy()

    normalized = frame.copy()
    normalized["cik"] = normalized["cik"].astype(str)
    return normalized[normalized["cik"].isin(values)].copy()
