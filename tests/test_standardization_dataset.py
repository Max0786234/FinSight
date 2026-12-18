from decimal import Decimal

import pandas as pd
import pytest

from finsight.standardization.dataset import DatasetBuildResult, write_financial_dataset
from tests.conftest import SEC_ROOT


@pytest.mark.sec_data
def test_normalized_dataset_keeps_all_candidates_and_excludes_flow_q4(financial_dataset):
    assert len(financial_dataset.companies) == 12
    assert financial_dataset.facts["cik"].nunique() == 12
    assert not (
        financial_dataset.facts["data_type"].eq("FLOW") & financial_dataset.facts["fiscal_quarter"].eq("Q4")
    ).any()
    assert not financial_dataset.facts.duplicated(
        ["cik", "fiscal_year", "fiscal_quarter", "period_end", "metric"]
    ).any()


@pytest.mark.sec_data
def test_normalized_apple_revenue_uses_exact_tag_and_reported_fact(financial_dataset):
    matches = financial_dataset.facts.loc[
        financial_dataset.facts["cik"].eq("320193")
        & financial_dataset.facts["fiscal_year"].eq(2025)
        & financial_dataset.facts["fiscal_quarter"].eq("Q2")
        & financial_dataset.facts["metric"].eq("REVENUE")
    ]

    assert len(matches) == 1
    row = matches.iloc[0]
    assert row["source_tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert row["calculation_method"] == "reported_standalone"
    assert Decimal(str(row["value"])) == Decimal("95359000000")


@pytest.mark.sec_data
def test_segment_facts_are_not_used_as_company_totals(financial_dataset):
    normalized = financial_dataset.facts.loc[
        financial_dataset.facts["cik"].eq("320193")
        & financial_dataset.facts["fiscal_year"].eq(2025)
        & financial_dataset.facts["fiscal_quarter"].eq("Q2")
        & financial_dataset.facts["metric"].eq("REVENUE")
    ].iloc[0]
    raw = pd.read_csv(
        SEC_ROOT / "2025q2" / "num.txt",
        sep="\t",
        dtype={
            "adsh": "string",
            "tag": "string",
            "segments": "string",
            "coreg": "string",
            "ddate": "string",
            "qtrs": "string",
            "value": "string",
        },
        usecols=["adsh", "tag", "segments", "coreg", "ddate", "qtrs", "value"],
    )
    filing_facts = raw.loc[
        raw["adsh"].eq("0000320193-25-000057")
        & raw["tag"].eq(normalized["source_tag"])
        & raw["ddate"].eq("20250331")
        & raw["qtrs"].eq("1")
    ]
    consolidated = filing_facts.loc[filing_facts["segments"].isna() & filing_facts["coreg"].isna()]

    assert filing_facts["segments"].notna().any()
    assert len(consolidated) == 1
    assert Decimal(str(normalized["value"])) == Decimal(consolidated.iloc[0]["value"])


@pytest.mark.sec_data
def test_instant_metrics_use_period_end_facts(financial_dataset):
    apple_assets = financial_dataset.facts.loc[
        financial_dataset.facts["cik"].eq("320193")
        & financial_dataset.facts["fiscal_year"].eq(2025)
        & financial_dataset.facts["fiscal_quarter"].eq("Q2")
        & financial_dataset.facts["metric"].eq("TOTAL_ASSETS")
    ]

    assert len(apple_assets) == 1
    assert apple_assets.iloc[0]["period_end"].isoformat() == "2025-03-31"
    assert apple_assets.iloc[0]["data_type"] == "INSTANT"
    assert apple_assets.iloc[0]["calculation_method"] == "reported_instant"


def test_empty_warning_report_is_valid_header_only_csv(tmp_path):
    result = DatasetBuildResult(
        facts=pd.DataFrame(),
        warnings=pd.DataFrame(columns=["cik", "fiscal_year", "fiscal_period", "fiscal_quarter", "metric", "reason"]),
        companies=pd.DataFrame(columns=["cik", "company"]),
    )

    write_financial_dataset(result, tmp_path)

    warnings = pd.read_csv(tmp_path / "normalization_warnings.csv")
    assert warnings.empty
    assert "reason" in warnings.columns
