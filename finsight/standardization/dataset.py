from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pandas as pd

from finsight.ingestion.sec_loader import get_quarter_directories
from finsight.io import atomic_write_csv
from finsight.profiling.company_profile import CANDIDATE_CIKS
from finsight.profiling.quarterly_semantics import classify_fact_period, derive_quarter_from_ytd
from finsight.standardization.concepts import CONCEPT_RULES, METRIC_CATALOG, resolve_concept

DATASET_COLUMNS = [
    "company",
    "cik",
    "fiscal_year",
    "fiscal_quarter",
    "period_end",
    "metric",
    "value",
    "unit",
    "source_tag",
    "taxonomy_version",
    "source_adsh",
    "source_ddate",
    "source_qtrs",
    "calculation_method",
    "data_type",
    "source_value",
    "prior_source_adsh",
    "prior_source_ddate",
    "prior_source_qtrs",
    "prior_source_value",
]
WARNING_COLUMNS = ["cik", "fiscal_year", "fiscal_period", "fiscal_quarter", "metric", "reason"]


@dataclass
class DatasetBuildResult:
    facts: pd.DataFrame
    warnings: pd.DataFrame
    companies: pd.DataFrame


def build_financial_dataset(root: str | Path, companies: Mapping[str, str] | None = None) -> DatasetBuildResult:
    """Build quarterly facts for the company universe from the raw SEC files.

    ``companies`` maps CIK -> display name; it defaults to the configured universe.
    """
    universe = dict(CANDIDATE_CIKS if companies is None else companies)
    root_path = Path(root)
    filings: list[pd.DataFrame] = []
    evidence: list[pd.DataFrame] = []

    for quarter_dir in get_quarter_directories(root_path):
        sub_path = quarter_dir / "sub.txt"
        num_path = quarter_dir / "num.txt"
        pre_path = quarter_dir / "pre.txt"
        tag_path = quarter_dir / "tag.txt"
        if not all(path.exists() for path in (sub_path, num_path, pre_path, tag_path)):
            continue

        sub = pd.read_csv(
            sub_path,
            sep="\t",
            dtype={
                "adsh": "string",
                "cik": "string",
                "name": "string",
                "form": "string",
                "fy": "string",
                "fp": "string",
                "filed": "string",
            },
            usecols=["adsh", "cik", "name", "form", "period", "fy", "fp", "filed"],
        )
        sub["cik"] = sub["cik"].str.strip()
        sub = sub.loc[sub["cik"].isin(universe) & sub["form"].isin({"10-Q", "10-Q/A", "10-K", "10-K/A"})].copy()
        if sub.empty:
            continue

        sub["source_quarter"] = quarter_dir.name
        filings.append(sub)
        accession_ids = set(sub["adsh"])

        num = _read_sec_text_table(
            num_path, ["adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg", "value"]
        )
        num = num.loc[
            num["adsh"].isin(accession_ids)
            & num["tag"].isin(CONCEPT_RULES)
            & num["segments"].isna()
            & num["coreg"].isna()
        ].copy()
        if num.empty:
            continue

        pre = _read_sec_text_table(pre_path, ["adsh", "tag", "version", "stmt", "plabel"])
        pre = pre.loc[pre["adsh"].isin(accession_ids) & pre["tag"].isin(set(num["tag"]))].drop_duplicates(
            ["adsh", "tag", "version", "stmt", "plabel"]
        )

        tag = _read_sec_text_table(tag_path, ["tag", "version", "abstract", "datatype"]).drop_duplicates(
            ["tag", "version"]
        )

        joined = (
            num.merge(sub, on="adsh", how="inner", validate="many_to_one")
            .merge(pre, on=["adsh", "tag", "version"], how="inner")
            .merge(tag, on=["tag", "version"], how="left", validate="many_to_one")
        )
        if joined.empty:
            continue

        resolved_rows = []
        for row in joined.to_dict(orient="records"):
            rule = resolve_concept(
                row["tag"],
                row["stmt"],
                row["plabel"],
                {"tag": row["tag"], "datatype": row["datatype"], "abstract": row["abstract"]}
                if pd.notna(row["datatype"])
                else None,
            )
            if rule is None:
                continue
            row["metric"] = rule.metric_code
            row["data_type"] = rule.data_type
            row["priority"] = rule.priority
            resolved_rows.append(row)

        if resolved_rows:
            evidence.append(pd.DataFrame(resolved_rows))

    all_submissions = pd.concat(filings, ignore_index=True) if filings else pd.DataFrame()
    companies = pd.DataFrame([{"cik": cik, "company": name} for cik, name in universe.items()])
    if all_submissions.empty or not evidence:
        return DatasetBuildResult(
            pd.DataFrame(columns=DATASET_COLUMNS),
            pd.DataFrame(columns=WARNING_COLUMNS),
            companies,
        )

    all_submissions["period_token"] = all_submissions["period"].map(_sec_date)
    all_submissions["filed_token"] = all_submissions["filed"].map(_sec_date)
    all_submissions["fy_num"] = all_submissions["fy"].map(_integer_token)
    valid_periods = all_submissions["fp"].isin({"Q1", "Q2", "Q3", "FY"})
    all_submissions = all_submissions.loc[valid_periods].copy()
    all_submissions = all_submissions.sort_values(["filed_token", "adsh"], kind="stable").drop_duplicates(
        ["cik", "fy_num", "fp", "period_token"], keep="last"
    )
    latest_ads = set(all_submissions["adsh"])

    raw_facts = pd.concat(evidence, ignore_index=True)
    raw_facts = raw_facts.loc[raw_facts["adsh"].isin(latest_ads)].copy()
    raw_facts["period_token"] = raw_facts["period"].map(_sec_date)
    raw_facts["ddate_token"] = raw_facts["ddate"].map(_sec_date)
    raw_facts["fy_num"] = raw_facts["fy"].map(_integer_token)
    raw_facts["qtrs_num"] = raw_facts["qtrs"].map(_integer_token)
    raw_facts["value_decimal"] = raw_facts["value"].map(_decimal_value)
    raw_facts = raw_facts.loc[
        raw_facts["value_decimal"].notna() & raw_facts["ddate_token"].eq(raw_facts["period_token"])
    ].copy()
    raw_facts["fiscal_quarter"] = raw_facts["fp"].map(_fiscal_quarter)

    candidates = []
    warnings = []
    period_keys = ["cik", "fy_num", "fp", "period_token"]
    for key, period_facts in raw_facts.groupby(period_keys, dropna=False, sort=False):
        cik, fiscal_year, fiscal_period, period_end = key
        form = str(period_facts["form"].iloc[0])
        fiscal_quarter = _fiscal_quarter(fiscal_period)

        if fiscal_quarter == "Q4":
            period_facts = period_facts.loc[period_facts["data_type"].eq("INSTANT")]

        for metric, (data_type, _) in METRIC_CATALOG.items():
            matching = period_facts.loc[period_facts["metric"].eq(metric)].copy()
            if data_type == "INSTANT":
                matching = matching.loc[matching["qtrs_num"].eq(0)]
                selected, warning = _select_candidate(matching, key, metric, "reported_instant")
                if warning:
                    warnings.append(warning)
                if selected is not None:
                    candidates.append(_dataset_record(selected, fiscal_quarter, "reported_instant", universe))
                continue

            if fiscal_quarter == "Q4" or form not in {"10-Q", "10-Q/A"}:
                continue
            # Explicit bool dtype: an empty frame's .map() result is not boolean, and combining it
            # with `&` is deprecated (raises in pandas 4).
            is_standalone = pd.Series(
                [
                    classify_fact_period(value, form, str(fiscal_period)) == "standalone_quarter"
                    for value in matching["qtrs"]
                ],
                index=matching.index,
                dtype=bool,
            )
            direct = matching.loc[matching["qtrs_num"].eq(1) & is_standalone]
            selected, warning = _select_candidate(direct, key, metric, "reported_standalone")
            if warning:
                warnings.append(warning)
            if selected is not None:
                candidates.append(_dataset_record(selected, fiscal_quarter, "reported_standalone", universe))
                continue

            quarter_number = int(fiscal_quarter[1])
            if quarter_number not in {2, 3}:
                continue
            current_ytd = matching.loc[matching["qtrs_num"].eq(quarter_number)]
            previous_period = _previous_period_facts(raw_facts, str(cik), int(fiscal_year), quarter_number - 1)
            previous_ytd = previous_period.loc[
                previous_period["metric"].eq(metric) & previous_period["qtrs_num"].eq(quarter_number - 1)
            ]
            pair, warning = _select_matching_ytd(current_ytd, previous_ytd, key, metric)
            if warning:
                warnings.append(warning)
            if pair is None:
                continue
            current, previous = pair
            try:
                derived = derive_quarter_from_ytd(current, previous)
            except ValueError as error:
                warnings.append(
                    {
                        "cik": cik,
                        "fiscal_year": fiscal_year,
                        "fiscal_quarter": fiscal_quarter,
                        "metric": metric,
                        "reason": str(error),
                    }
                )
                continue
            record = _dataset_record(current, fiscal_quarter, "ytd_difference", universe)
            record["value"] = derived["value"]
            record["source_adsh"] = derived["source_filing"]
            record["prior_source_adsh"] = str(previous["adsh"])
            record["prior_source_ddate"] = datetime.strptime(str(previous["ddate_token"]), "%Y%m%d").date()
            record["prior_source_qtrs"] = int(previous["qtrs_num"])
            record["prior_source_value"] = _decimal_value(previous["value"])
            candidates.append(record)

    facts = pd.DataFrame(candidates, columns=DATASET_COLUMNS)
    if not facts.empty:
        facts = (
            facts.drop_duplicates(["cik", "fiscal_year", "fiscal_quarter", "period_end", "metric"], keep="last")
            .sort_values(["cik", "fiscal_year", "fiscal_quarter", "metric"])
            .reset_index(drop=True)
        )
    return DatasetBuildResult(facts, pd.DataFrame(warnings, columns=WARNING_COLUMNS), companies)


def _read_sec_text_table(path: Path, columns: list[str]) -> pd.DataFrame:
    """Read SEC tab-separated columns as text with pandas' pyarrow parser.

    Profiling showed CSV parsing was ~85% of the build; the multi-threaded pyarrow parser reads
    num.txt about 5x faster than the C parser. Its output was verified identical to the C parser
    (values and missing-value positions, ~14M rows) and the full build output is byte-identical.
    """
    frame = pd.read_csv(path, sep="\t", usecols=columns, dtype=dict.fromkeys(columns, "string"), engine="pyarrow")
    return frame[columns]


def write_financial_dataset(result: DatasetBuildResult, output_dir: str | Path) -> None:
    target = Path(output_dir)
    atomic_write_csv(result.facts, target / "financial_facts.csv")
    atomic_write_csv(result.warnings, target / "normalization_warnings.csv")
    atomic_write_csv(result.companies, target / "companies.csv")


def read_financial_dataset(input_dir: str | Path) -> DatasetBuildResult:
    """Read artifacts written by ``write_financial_dataset`` back with the types the build produced.

    Monetary columns come back as exact ``Decimal`` values (never floats) and dates as ``date``
    objects, so a resumed pipeline loads exactly what a fresh build would have loaded.
    """
    source = Path(input_dir)
    monetary = {column: _decimal_or_none for column in ("value", "source_value", "prior_source_value")}
    facts = pd.read_csv(
        source / "financial_facts.csv",
        dtype={column: "string" for column in FACT_TEXT_COLUMNS} | {"fiscal_year": "int64", "source_qtrs": "int64"},
        converters=monetary,
    )
    for column in ("period_end", "source_ddate", "prior_source_ddate"):
        facts[column] = pd.Series(
            [None if pd.isna(value) else date.fromisoformat(str(value)[:10]) for value in facts[column]],
            index=facts.index,
            dtype=object,
        )
    facts["prior_source_qtrs"] = pd.to_numeric(facts["prior_source_qtrs"]).astype("float64")
    warnings = pd.read_csv(source / "normalization_warnings.csv", dtype="string")
    companies = pd.read_csv(source / "companies.csv", dtype="string")
    return DatasetBuildResult(facts=facts, warnings=warnings, companies=companies)


FACT_TEXT_COLUMNS = (
    "company",
    "cik",
    "fiscal_quarter",
    "metric",
    "unit",
    "source_tag",
    "taxonomy_version",
    "source_adsh",
    "calculation_method",
    "data_type",
    "prior_source_adsh",
)


def _decimal_or_none(text: str) -> Decimal | None:
    return Decimal(text) if text.strip() else None


def _select_candidate(
    rows: pd.DataFrame, period_key: tuple[Any, ...], metric: str, method: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if rows.empty:
        return None, None
    rows = rows.sort_values(["priority", "tag", "version", "adsh"], kind="stable")
    priority = rows["priority"].min()
    best = rows.loc[rows["priority"].eq(priority)].drop_duplicates(
        ["tag", "version", "ddate", "qtrs", "uom", "value_decimal"]
    )
    if best["value_decimal"].nunique() > 1:
        return None, {
            "cik": period_key[0],
            "fiscal_year": period_key[1],
            "fiscal_period": period_key[2],
            "metric": metric,
            "reason": "Conflicting same-priority exact concepts; left unavailable",
        }
    selected = best.iloc[0].to_dict()
    return selected, None


def _select_matching_ytd(
    current: pd.DataFrame, previous: pd.DataFrame, period_key: tuple[Any, ...], metric: str
) -> tuple[tuple[dict[str, Any], dict[str, Any]] | None, dict[str, Any] | None]:
    pairs = []
    for current_row in current.to_dict(orient="records"):
        for previous_row in previous.to_dict(orient="records"):
            identity = ("tag", "version", "uom", "segments", "coreg")
            if any(_token(current_row.get(field)) != _token(previous_row.get(field)) for field in identity):
                continue
            if current_row.get("priority") != previous_row.get("priority"):
                continue
            pairs.append((current_row, previous_row))
    if not pairs:
        return None, None
    pairs.sort(key=lambda pair: (pair[0]["priority"], pair[0]["tag"], pair[0]["version"]))
    best_priority = pairs[0][0]["priority"]
    best = [pair for pair in pairs if pair[0]["priority"] == best_priority]
    if len({pair[0]["value_decimal"] - pair[1]["value_decimal"] for pair in best}) > 1:
        return None, {
            "cik": period_key[0],
            "fiscal_year": period_key[1],
            "fiscal_period": period_key[2],
            "metric": metric,
            "reason": "Conflicting same-priority YTD concepts; left unavailable",
        }
    return best[0], None


def _previous_period_facts(facts: pd.DataFrame, cik: str, fy: int, quarter: int) -> pd.DataFrame:
    previous_fp = f"Q{quarter}"
    return facts.loc[
        facts["cik"].eq(cik)
        & facts["fy_num"].eq(fy)
        & facts["fp"].eq(previous_fp)
        & facts["form"].isin({"10-Q", "10-Q/A"})
    ]


def _dataset_record(row: dict[str, Any], quarter: str, method: str, universe: Mapping[str, str]) -> dict[str, Any]:
    return {
        "company": universe[str(row["cik"])],
        "cik": str(row["cik"]),
        "fiscal_year": int(row["fy_num"]),
        "fiscal_quarter": quarter,
        "period_end": datetime.strptime(str(row["period_token"]), "%Y%m%d").date(),
        "metric": row["metric"],
        "value": row["value_decimal"],
        "unit": str(row["uom"]),
        "source_tag": str(row["tag"]),
        "taxonomy_version": str(row["version"]),
        "source_adsh": str(row["adsh"]),
        "source_ddate": datetime.strptime(str(row["ddate_token"]), "%Y%m%d").date(),
        "source_qtrs": int(row["qtrs_num"]),
        "calculation_method": method,
        "data_type": row["data_type"],
        "source_value": row["value_decimal"],
        "prior_source_adsh": None,
        "prior_source_ddate": None,
        "prior_source_qtrs": None,
        "prior_source_value": None,
    }


def _sec_date(value: Any) -> str:
    token = _token(value)
    if len(token) != 8 or not token.isdigit():
        return ""
    return token


def _integer_token(value: Any) -> int | None:
    token = _token(value)
    if not token:
        return None
    try:
        return int(Decimal(token))
    except (InvalidOperation, ValueError):
        return None


def _decimal_value(value: Any) -> Decimal | None:
    if value is None or pd.isna(value):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _fiscal_quarter(fp: Any) -> str:
    token = _token(fp).upper()
    return "Q4" if token == "FY" else token if token in {"Q1", "Q2", "Q3"} else ""


def _token(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    token = str(value).strip()
    if token.endswith(".0") and token[:-2].isdigit():
        return token[:-2]
    return token
