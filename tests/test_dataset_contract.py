from decimal import Decimal

import pandas as pd
import pytest

from finsight.standardization.contract import (
    DatasetContractError,
    check_dataset_contract,
    require_dataset_contract,
)
from tests.sec_fixtures import SYNTHETIC_COMPANIES


def _rules(facts, companies):
    return {violation.rule for violation in check_dataset_contract(facts, companies, SYNTHETIC_COMPANIES)}


def test_synthetic_dataset_satisfies_the_contract(synthetic_dataset):
    assert check_dataset_contract(synthetic_dataset.facts, synthetic_dataset.companies, SYNTHETIC_COMPANIES) == []


def _first(facts, method):
    return facts.index[facts["calculation_method"].eq(method)][0]


@pytest.mark.parametrize(
    ("method", "column", "bad_value", "rule"),
    [
        ("reported_standalone", "unit", "EUR", "reporting_unit_is_usd"),
        ("reported_standalone", "metric", "EBITDA", "known_metric"),
        ("reported_instant", "data_type", "FLOW", "data_type_matches_catalog"),
        ("reported_standalone", "source_qtrs", 4, "source_period_length_matches_method"),
        ("ytd_difference", "prior_source_qtrs", 2, "prior_ytd_is_one_quarter_shorter"),
        ("ytd_difference", "prior_source_value", None, "derived_flow_has_prior_ytd"),
        ("reported_standalone", "calculation_method", "annual_difference", "known_calculation_method"),
        ("reported_standalone", "cik", "9999999", "cik_has_company_row"),
        ("reported_standalone", "fiscal_quarter", "FY", "fiscal_quarter_label"),
    ],
)
def test_each_rule_rejects_its_violation(synthetic_dataset, method, column, bad_value, rule):
    facts = synthetic_dataset.facts.copy()
    facts[column] = facts[column].astype(object)
    facts.loc[_first(facts, method), column] = bad_value
    assert rule in _rules(facts, synthetic_dataset.companies)


def test_derived_value_must_equal_current_minus_prior_ytd(synthetic_dataset):
    facts = synthetic_dataset.facts.copy()
    facts["value"] = facts["value"].astype(object)
    index = _first(facts, "ytd_difference")
    facts.loc[index, "value"] = Decimal(str(facts.loc[index, "value"])) + Decimal("0.000001")
    assert _rules(facts, synthetic_dataset.companies) == {"value_equals_source_arithmetic"}


def test_duplicate_fact_key_is_rejected(synthetic_dataset):
    facts = synthetic_dataset.facts
    doubled = facts.loc[[facts.index[0]]]
    assert "unique_fact_key" in _rules(pd.concat([facts, doubled]), synthetic_dataset.companies)


def test_empty_dataset_is_rejected_before_it_can_prune_the_database(synthetic_dataset):
    with pytest.raises(DatasetContractError, match="non_empty_dataset"):
        require_dataset_contract(synthetic_dataset.facts.iloc[0:0], synthetic_dataset.companies)
