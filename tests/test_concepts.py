from finsight.standardization.concepts import resolve_concept


def tag_definition(tag: str, datatype: str = "monetary", abstract: str = "0") -> dict:
    return {"tag": tag, "datatype": datatype, "abstract": abstract}


def test_exact_revenue_tag_requires_income_statement_and_controlled_label():
    tag = "RevenueFromContractWithCustomerExcludingAssessedTax"
    definition = tag_definition(tag)

    assert resolve_concept(tag, "IS", "Total revenue", definition).metric_code == "REVENUE"
    assert resolve_concept(tag, "CF", "Revenue", definition) is None
    assert resolve_concept(tag, "IS", "Deferred revenue current", definition) is None
    assert resolve_concept("DeferredRevenueCurrent", "IS", "Revenue", definition) is None


def test_operating_cash_flow_requires_cash_flow_statement_context():
    tag = "NetCashProvidedByUsedInOperatingActivities"
    definition = tag_definition(tag)

    assert (
        resolve_concept(tag, "CF", "Net cash provided by operating activities", definition).metric_code
        == "OPERATING_CASH_FLOW"
    )
    assert resolve_concept(tag, "BS", "Net cash provided by operating activities", definition) is None


def test_productive_assets_capex_uses_observed_exact_presentation_labels():
    tag = "PaymentsToAcquireProductiveAssets"
    definition = tag_definition(tag)

    assert (
        resolve_concept(
            tag, "CF", "Purchases related to property and equipment and intangible assets", definition
        ).metric_code
        == "CAPEX"
    )
    assert resolve_concept(tag, "CF", "Capital expenditures", definition).metric_code == "CAPEX"
    assert resolve_concept(tag, "CF", "Intangible assets", definition) is None


def test_abstract_and_nonmonetary_tag_definitions_are_rejected():
    tag = "Assets"

    assert resolve_concept(tag, "BS", "Total assets", tag_definition(tag, abstract="1")) is None
    assert resolve_concept(tag, "BS", "Total assets", tag_definition(tag, datatype="stringItemType")) is None
    assert resolve_concept(tag, "BS", "Total assets", None) is None
