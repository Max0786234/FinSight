from decimal import Decimal
from functools import cache

import pandas as pd
import pytest

from finsight.profiling.quarterly_semantics import (
    classify_fact_period,
    derive_quarter_from_ytd,
    select_latest_filing_facts,
)
from tests.conftest import SEC_ROOT as DATA_DIR

pytestmark = pytest.mark.sec_data
APPLE_Q1_ADSH = "0000320193-25-000008"
APPLE_Q2_ADSH = "0000320193-25-000057"


@cache
def load_filing(source_quarter: str, adsh: str) -> tuple[dict, pd.DataFrame]:
    quarter_dir = DATA_DIR / source_quarter
    submission = pd.read_csv(
        quarter_dir / "sub.txt",
        sep="\t",
        dtype={"adsh": "string", "cik": "string", "form": "string", "fy": "string", "fp": "string", "filed": "string"},
        usecols=["adsh", "cik", "form", "fy", "fp", "period", "filed"],
    )
    metadata = submission.loc[submission["adsh"].eq(adsh)].iloc[0].to_dict()
    facts = pd.read_csv(
        quarter_dir / "num.txt",
        sep="\t",
        dtype={
            "adsh": "string",
            "tag": "string",
            "version": "string",
            "ddate": "string",
            "qtrs": "string",
            "uom": "string",
            "segments": "string",
            "coreg": "string",
            "value": "string",
        },
        usecols=["adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg", "value"],
    )
    facts = facts.loc[facts["adsh"].eq(adsh) & facts["segments"].isna() & facts["coreg"].isna()]
    facts = facts.merge(submission.loc[submission["adsh"].eq(adsh)], on="adsh", how="left")
    return metadata, facts


def fact(facts: pd.DataFrame, tag: str, ddate: str, qtrs: str) -> dict:
    matches = facts.loc[facts["tag"].eq(tag) & facts["ddate"].eq(ddate) & facts["qtrs"].eq(qtrs)]
    assert len(matches) == 1
    return matches.iloc[0].to_dict()


@pytest.fixture(scope="module")
def apple_facts():
    q1_meta, q1_facts = load_filing("2025q1", APPLE_Q1_ADSH)
    q2_meta, q2_facts = load_filing("2025q2", APPLE_Q2_ADSH)
    return q1_meta, q1_facts, q2_meta, q2_facts


def test_standalone_quarter_fact_from_actual_filing(apple_facts):
    _, _, q2_meta, q2_facts = apple_facts
    revenue = fact(
        q2_facts,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "20250331",
        "1",
    )

    assert q2_meta["form"] == "10-Q"
    assert q2_meta["fp"] == "Q2"
    assert classify_fact_period(revenue["qtrs"], revenue["form"], revenue["fp"]) == "standalone_quarter"
    assert Decimal(revenue["value"]) == Decimal("95359000000")


def test_ytd_derivation_matches_actual_standalone_revenue_and_ocf(apple_facts):
    _, q1_facts, _, q2_facts = apple_facts
    revenue_tag = "RevenueFromContractWithCustomerExcludingAssessedTax"
    q1_revenue = fact(q1_facts, revenue_tag, "20241231", "1")
    q2_revenue_ytd = fact(q2_facts, revenue_tag, "20250331", "2")
    q2_revenue_direct = fact(q2_facts, revenue_tag, "20250331", "1")
    derived_revenue = derive_quarter_from_ytd(q2_revenue_ytd, q1_revenue)

    assert derived_revenue["value"] == Decimal("95359000000")
    assert derived_revenue["value"] == Decimal(q2_revenue_direct["value"])
    assert derived_revenue["calculation_method"] == "ytd_difference"
    assert derived_revenue["unit"] == "USD"

    ocf_tag = "NetCashProvidedByUsedInOperatingActivities"
    q1_ocf = fact(q1_facts, ocf_tag, "20241231", "1")
    q2_ocf_ytd = fact(q2_facts, ocf_tag, "20250331", "2")
    assert not (q2_facts["tag"].eq(ocf_tag) & q2_facts["ddate"].eq("20250331") & q2_facts["qtrs"].eq("1")).any()
    derived_ocf = derive_quarter_from_ytd(q2_ocf_ytd, q1_ocf)
    assert Decimal(q2_ocf_ytd["value"]) == Decimal("53887000000")
    assert Decimal(q1_ocf["value"]) == Decimal("29935000000")
    assert derived_ocf["value"] == Decimal("23952000000")


def test_q3_ytd_derivation_matches_actual_standalone_revenue():
    _, q2_facts = load_filing("2025q2", APPLE_Q2_ADSH)
    _, q3_facts = load_filing("2025q3", "0000320193-25-000073")
    tag = "RevenueFromContractWithCustomerExcludingAssessedTax"
    q2_ytd = fact(q2_facts, tag, "20250331", "2")
    q3_ytd = fact(q3_facts, tag, "20250630", "3")
    q3_standalone = fact(q3_facts, tag, "20250630", "1")

    derived = derive_quarter_from_ytd(q3_ytd, q2_ytd)

    assert derived["value"] == Decimal(q3_standalone["value"])


def test_annual_fact_is_excluded_from_quarterly_series():
    annual_meta, annual_facts = load_filing("2025q4", "0000320193-25-000079")
    revenue = fact(
        annual_facts,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "20250930",
        "4",
    )

    assert annual_meta["form"] == "10-K"
    assert annual_meta["fp"] == "FY"
    assert classify_fact_period(revenue["qtrs"], annual_meta["form"], annual_meta["fp"]) == "annual"


def test_instant_balance_sheet_fact_uses_qtrs_zero():
    _, q2_facts = load_filing("2025q2", APPLE_Q2_ADSH)
    assets = fact(q2_facts, "Assets", "20250331", "0")

    assert classify_fact_period(assets["qtrs"], "10-Q", "Q2") == "instant"
    assert Decimal(assets["value"]) == Decimal("331233000000")


def test_ytd_derivation_rejects_unit_mismatch(apple_facts):
    _, q1_facts, _, q2_facts = apple_facts
    tag = "NetCashProvidedByUsedInOperatingActivities"
    q1_ocf = fact(q1_facts, tag, "20241231", "1")
    q2_ocf_ytd = fact(q2_facts, tag, "20250331", "2")
    q2_ocf_ytd["uom"] = "EUR"

    with pytest.raises(ValueError, match="uom"):
        derive_quarter_from_ytd(q2_ocf_ytd, q1_ocf)


def test_duplicate_facts_and_duplicate_filings_resolve_deterministically(apple_facts):
    _, _, _, q2_facts = apple_facts
    row = fact(q2_facts, "Assets", "20250331", "0")
    duplicate = dict(row)
    later_filing = dict(row, adsh="0000320193-25-000099", filed="20251101", value="332000000000")
    facts = pd.DataFrame([row, duplicate, later_filing])

    selected = select_latest_filing_facts(facts)

    assert len(selected) == 1
    assert selected.iloc[0]["adsh"] == "0000320193-25-000099"
    assert selected.iloc[0]["value"] == "332000000000"


def test_actual_candidate_filings_confirm_different_fiscal_calendars():
    examples = [
        ("2023q2", "0000320193-23-000064", "Q2", "20230331"),
        ("2023q1", "0001564590-23-000733", "Q2", "20221231"),
        ("2023q3", "0001045810-23-000175", "Q2", "20230731"),
        ("2023q3", "0001652044-23-000070", "Q2", "20230630"),
    ]

    observed = []
    for source_quarter, adsh, fiscal_period, period_end in examples:
        metadata, _ = load_filing(source_quarter, adsh)
        actual_period_end = str(int(float(metadata["period"])))
        observed.append((metadata["fp"], actual_period_end))
        assert metadata["form"] == "10-Q"
        assert metadata["fp"] == fiscal_period
        assert actual_period_end == period_end

    assert len({period_end for _, period_end in observed}) == 4
