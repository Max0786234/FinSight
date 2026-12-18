from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from finsight.api import app, get_service
from finsight.database import create_schema, load_financial_data
from finsight.p3_sql import apply_analytics_views
from finsight.repository import FinancialRepository
from finsight.services import FinancialService, InvalidRequestError, NotFoundError, edgar_filing_index_url
from tests.sec_fixtures import ALPHA_CIK, JANUARY_CIK


class FakeRepository:
    """In-memory stand-in with the repository's interface."""

    def ping(self):
        return None

    def companies(self):
        return [
            {
                "cik": "320193",
                "company": "APPLE INC",
                "period_count": 2,
                "first_period_end": date(2024, 3, 30),
                "last_period_end": date(2024, 6, 29),
            }
        ]

    def company(self, cik):
        return {"cik": "320193", "company": "APPLE INC"} if cik == "320193" else None

    def metrics(self):
        return [{"metric_code": "REVENUE", "data_type": "FLOW", "description": "Revenue"}]

    def facts(self, cik, metric=None, start=None, end=None):
        return [
            {
                "fact_id": 7,
                "cik": cik,
                "fiscal_year": 2024,
                "fiscal_quarter": "Q3",
                "period_end": date(2024, 6, 29),
                "metric_code": "REVENUE",
                "data_type": "FLOW",
                "value": Decimal("85777000000.000000"),
                "unit": "USD",
                "calculation_method": "ytd_difference",
                "source_tag": "Revenues",
                "taxonomy_version": "us-gaap/2023",
                "source_adsh": "0000320193-24-000081|0000320193-24-000069",
            }
        ]

    def fact(self, fact_id):
        if fact_id != 7:
            return None
        return {
            **self.facts("320193")[0],
            "company": "APPLE INC",
            "source_ddate": date(2024, 6, 29),
            "source_qtrs": 3,
            "source_value": Decimal("296105000000"),
            "prior_source_adsh": "0000320193-24-000069",
            "prior_source_ddate": date(2024, 3, 30),
            "prior_source_qtrs": 2,
            "prior_source_value": Decimal("210328000000"),
        }

    def fact_sources(self, fact_id):
        common = {"source_tag": "Revenues", "taxonomy_version": "us-gaap/2023", "unit": "USD"}
        return [
            {
                **common,
                "source_role": "current_ytd",
                "source_adsh": "0000320193-24-000081",
                "ddate": date(2024, 6, 29),
                "qtrs": 3,
                "value": Decimal("296105000000"),
            },
            {
                **common,
                "source_role": "prior_ytd",
                "source_adsh": "0000320193-24-000069",
                "ddate": date(2024, 3, 30),
                "qtrs": 2,
                "value": Decimal("210328000000"),
            },
        ]

    def ratios(self, cik):
        return [{"period_end": date(2024, 6, 29), "free_cash_flow": Decimal("28000000000.000000")}]

    def period_kpis(self, cik):
        return [{"period_end": date(2024, 6, 29), "net_margin_pct": Decimal("25.0012")}]


@pytest.fixture
def client():
    app.dependency_overrides[get_service] = lambda: FinancialService(FakeRepository())
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_edgar_link_uses_the_archive_folder_and_index_page():
    assert edgar_filing_index_url("0000320193", "0000320193-24-000081") == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019324000081/0000320193-24-000081-index.htm"
    )
    with pytest.raises(InvalidRequestError):
        edgar_filing_index_url("320193", "../../etc")


def test_service_validates_identifiers_and_filters():
    service = FinancialService(FakeRepository())
    assert service.normalize_cik("0000320193") == "320193"
    for bad in ("abc", "0", "12345678901"):
        with pytest.raises(InvalidRequestError):
            service.normalize_cik(bad)
    with pytest.raises(NotFoundError):
        service.facts("789019")
    with pytest.raises(InvalidRequestError, match="unknown metric"):
        service.facts("320193", metric="EBITDA")
    with pytest.raises(InvalidRequestError, match="start"):
        service.facts("320193", start=date(2025, 1, 1), end=date(2024, 1, 1))


def test_provenance_explains_and_rechecks_a_derived_quarter():
    result = FinancialService(FakeRepository()).provenance(7)
    assert result["arithmetic_check"]["difference"] == Decimal("85777000000")
    assert result["arithmetic_check"]["matches_stored_value"] is True
    assert "year-to-date" in result["derivation"]
    assert all(s["edgar_filing_index_url"].startswith("https://www.sec.gov/Archives/") for s in result["sources"])


def test_http_layer_status_codes_and_exact_decimal_strings(client):
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}
    facts = client.get("/companies/0000320193/facts", params={"metric": "revenue"})
    assert facts.status_code == 200
    assert facts.json()["facts"][0]["value"] == "85777000000.000000"  # string, never a float
    assert client.get("/companies/789019/facts").status_code == 404
    assert client.get("/companies/abc/facts").status_code == 422
    assert client.get("/companies/320193/facts", params={"start": "not-a-date"}).status_code == 422
    assert client.get("/facts/999/provenance").status_code == 404
    assert client.get("/facts/0/provenance").status_code == 422
    assert client.get("/companies/320193/kpis").json()["periods"][0]["net_margin_pct"] == "25.0012"
    assert client.get("/companies/320193/ratios").json()["periods"][0]["free_cash_flow"] == "28000000000.000000"
    assert client.get("/quality").status_code == 404  # no report configured
    assert client.post("/companies").status_code == 405  # read-only


def test_openapi_lists_only_read_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert {method for ops in paths.values() for method in ops} == {"get"}


@pytest.mark.postgres
def test_endpoints_against_postgres(pg_engine, synthetic_dataset, tmp_path):
    create_schema(pg_engine)
    load_financial_data(pg_engine, synthetic_dataset.facts, synthetic_dataset.companies)
    apply_analytics_views(pg_engine)
    (tmp_path / "p5_summary.json").write_text(
        '{"generated_at": "t", "overall_status": "PASS", "counts": {"PASS": 1}, "finding_count": 1}', encoding="utf-8"
    )
    (tmp_path / "p5_findings.csv").write_text("category,check\nPASS,x\n", encoding="utf-8")
    app.dependency_overrides[get_service] = lambda: FinancialService(FinancialRepository(pg_engine), tmp_path)
    try:
        client = TestClient(app)
        assert {c["cik"] for c in client.get("/companies").json()} == {ALPHA_CIK, JANUARY_CIK}

        capex = client.get(f"/companies/{ALPHA_CIK}/facts", params={"metric": "CAPEX", "end": "2023-06-30"}).json()
        q2 = next(f for f in capex["facts"] if f["period_end"] == "2023-06-30")
        assert q2["calculation_method"] == "ytd_difference"
        assert Decimal(q2["value"]) == Decimal("60")

        provenance = client.get(f"/facts/{q2['fact_id']}/provenance").json()
        assert [s["source_role"] for s in provenance["sources"]] == ["current_ytd", "prior_ytd"]
        assert provenance["arithmetic_check"]["matches_stored_value"] is True

        ratios = client.get(f"/companies/{ALPHA_CIK}/ratios").json()["periods"]
        q2_ratios = next(r for r in ratios if r["period_end"] == "2023-06-30")
        assert Decimal(q2_ratios["free_cash_flow"]) == Decimal("290")

        kpis = client.get(f"/companies/{JANUARY_CIK}/kpis").json()
        assert len(kpis["periods"]) > 0
        assert client.get("/quality").json()["overall_status"] == "PASS"
        assert client.get("/health").json()["database"] == "ok"
    finally:
        app.dependency_overrides.clear()
