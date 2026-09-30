from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

CANDIDATE_CIKS = {
    "789019": "MICROSOFT CORP",
    "320193": "APPLE INC",
    "1018724": "AMAZON COM INC",
    "1045810": "NVIDIA CORP",
    "1652044": "ALPHABET INC.",
    "1326801": "META PLATFORMS, INC.",
    "50863": "INTEL CORP",
    "1341439": "ORACLE CORP",
    "858877": "CISCO SYSTEMS, INC.",
    "1065280": "NETFLIX INC",
    "1318605": "TESLA, INC.",
    "804328": "QUALCOMM INC/DE",
}

METRIC_PATTERNS = {
    "REVENUE": ["Revenue", "Revenues", "SalesRevenueNet", "NetSales", "SalesToCustomersNet"],
    "OPERATING_INCOME": ["OperatingIncome", "OperatingIncomeLoss", "IncomeFromOperations", "OperatingProfit"],
    "NET_INCOME": ["NetIncome", "NetIncomeLoss", "NetIncomeLossAttributableToCommon", "NetIncomeLossAttributableToParent"],
    "TOTAL_ASSETS": ["Assets", "TotalAssets", "AssetsCurrentAndNoncurrent"],
    "TOTAL_LIABILITIES": ["Liabilities", "TotalLiabilities", "LiabilitiesCurrent", "LiabilitiesAndStockholdersEquity"],
    "CASH": ["CashAndCashEquivalents", "CashAndCashEquivalentsAtCarryingValue", "CashAndCashEquivalentsAndShortTermInvestments"],
    "OPERATING_CASH_FLOW": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByOperatingActivities"],
    "CAPEX": ["CapitalExpenditures", "CapitalExpenditure", "PaymentsToAcquirePropertyPlantAndEquipment", "AdditionsToPropertyPlantAndEquipment"],
    "R_AND_D": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopment"],
}


def load_all_submissions(root: Path) -> pd.DataFrame:
    rows = []
    for quarter_dir in sorted(root.iterdir()):
        if not quarter_dir.is_dir() or "q" not in quarter_dir.name.lower():
            continue
        sub_path = quarter_dir / "sub.txt"
        if not sub_path.exists():
            continue

        df = pd.read_csv(
            sub_path,
            sep="\t",
            low_memory=False,
            dtype={"adsh": "string", "cik": "string", "name": "string", "form": "string", "fp": "string"},
        )
        if df.empty:
            continue
        df = df[["adsh", "cik", "name", "form", "period", "fy", "fp", "filed"]].copy()
        df["source_quarter"] = quarter_dir.name
        df["period_num"] = pd.to_numeric(df["period"], errors="coerce")
        rows.append(df)

    if not rows:
        return pd.DataFrame(columns=["adsh", "cik", "name", "form", "period", "fy", "fp", "filed", "source_quarter", "period_num"])

    result = pd.concat(rows, ignore_index=True)
    result["cik"] = result["cik"].astype(str).str.strip()
    result["name"] = result["name"].astype(str).str.strip()
    return result


def build_company_profile(root: Path) -> pd.DataFrame:
    sub = load_all_submissions(root)
    grouped = (
        sub.groupby(["cik", "name"], as_index=False)
        .agg(
            filings=("adsh", "nunique"),
            forms=("form", "nunique"),
            quarters=("source_quarter", "nunique"),
            earliest=("period_num", "min"),
            latest=("period_num", "max"),
        )
        .sort_values(["quarters", "filings"], ascending=False)
        .reset_index(drop=True)
    )
    return grouped


def metric_tag_matches(raw_tag: str, patterns: list[str]) -> bool:
    tag_text = str(raw_tag)
    for pattern in patterns:
        if re.search(re.escape(pattern), tag_text, flags=re.IGNORECASE):
            return True
    return False


def build_metric_coverage(root: Path, selected_ciks: dict[str, str]) -> pd.DataFrame:
    coverage_rows = []
    for quarter_dir in sorted(root.iterdir()):
        if not quarter_dir.is_dir() or "q" not in quarter_dir.name.lower():
            continue

        sub_path = quarter_dir / "sub.txt"
        num_path = quarter_dir / "num.txt"
        if not sub_path.exists() or not num_path.exists():
            continue

        sub = pd.read_csv(
            sub_path,
            sep="\t",
            low_memory=False,
            dtype={"adsh": "string", "cik": "string", "name": "string"},
        )
        sub = sub[sub["cik"].astype(str).isin(selected_ciks.keys())]
        if sub.empty:
            continue

        num = pd.read_csv(
            num_path,
            sep="\t",
            low_memory=False,
            usecols=["adsh", "tag", "ddate", "qtrs", "uom", "value"],
            dtype={"adsh": "string", "tag": "string", "uom": "string"},
        )
        if num.empty:
            continue

        merged = sub[["adsh", "cik", "name"]].merge(num, on="adsh", how="inner")
        merged["cik"] = merged["cik"].astype(str)

        for metric_name, patterns in METRIC_PATTERNS.items():
            matches = merged[merged["tag"].apply(lambda tag: metric_tag_matches(tag, patterns))]
            if matches.empty:
                continue

            raw_tags = sorted(matches["tag"].dropna().astype(str).unique().tolist())
            coverage_rows.append(
                {
                    "company": selected_ciks.get(matches["cik"].iloc[0], matches["name"].iloc[0]),
                    "cik": matches["cik"].iloc[0],
                    "metric": metric_name,
                    "raw_tags_found": "; ".join(raw_tags[:8]),
                    "number_of_observations": len(matches),
                    "number_of_periods": matches["ddate"].nunique(),
                    "coverage_percentage": round((matches["ddate"].nunique() / 14) * 100, 1),
                }
            )

    return pd.DataFrame(coverage_rows)


def main() -> None:
    out_dir = ROOT / "data" / "profiling"
    out_dir.mkdir(parents=True, exist_ok=True)

    company_profile = build_company_profile(ROOT)
    company_profile.to_csv(out_dir / "company_coverage.csv", index=False)

    metric_coverage = build_metric_coverage(ROOT, CANDIDATE_CIKS)
    metric_coverage.to_csv(out_dir / "metric_coverage.csv", index=False)

    print("company_coverage.csv written to", out_dir / "company_coverage.csv")
    print("metric_coverage.csv written to", out_dir / "metric_coverage.csv")
    print(company_profile.head(15).to_string(index=False))


if __name__ == "__main__":
    main()
