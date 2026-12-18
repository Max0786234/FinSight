from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from finsight.dashboard_data import (
    DashboardDataError,
    filter_periods,
    format_financial,
    format_percentage,
    latest_company_period,
    load_dashboard_data,
    read_csv_artifact,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def dashboard_env(isolated_settings, artifacts_root):
    """Point the dashboard at the configured artifacts directory for AppTest runs."""
    isolated_settings.setenv("FINSIGHT_DATA_DIR", str(artifacts_root))
    return artifacts_root


def test_read_csv_artifact_reports_missing_file_and_columns(tmp_path):
    missing_path = tmp_path / "missing.csv"
    with pytest.raises(DashboardDataError, match="Required dashboard artifact is missing"):
        read_csv_artifact(missing_path, ["company"])

    malformed_path = tmp_path / "malformed.csv"
    malformed_path.write_text("company,value\nAcme,1\n", encoding="utf-8")
    with pytest.raises(DashboardDataError, match="missing required columns: period_end"):
        read_csv_artifact(malformed_path, ["company", "period_end"])


def test_period_filter_preserves_missing_values_and_uses_actual_dates():
    frame = pd.DataFrame(
        {
            "company": ["NVIDIA CORP", "NVIDIA CORP", "OTHER CORP"],
            "fiscal_year": [2024, 2023, 2024],
            "fiscal_quarter": ["Q1", "Q4", "Q1"],
            "period_end": ["2023-04-30", "2024-01-31", "2023-04-30"],
            "revenue": [100.0, None, 500.0],
        }
    )

    filtered = filter_periods(
        frame,
        ["NVIDIA CORP"],
        date(2023, 1, 1),
        date(2024, 6, 30),
    )

    assert filtered["period_end"].dt.strftime("%Y-%m-%d").tolist() == [
        "2023-04-30",
        "2024-01-31",
    ]
    assert pd.isna(filtered.iloc[-1]["revenue"])
    assert len(filtered) == 2


def test_latest_period_uses_period_end_not_fiscal_year_label():
    frame = pd.DataFrame(
        {
            "company": ["NVIDIA CORP", "NVIDIA CORP"],
            "fiscal_year": [2024, 2023],
            "fiscal_quarter": ["Q1", "Q4"],
            "period_end": ["2023-04-30", "2024-01-31"],
        }
    )

    latest = latest_company_period(frame, "NVIDIA CORP")

    assert latest is not None
    assert latest["period_end"] == pd.Timestamp("2024-01-31")
    assert latest["fiscal_year"] == 2023


def test_formatters_label_missing_values_without_zero_filling():
    assert format_financial(None) == "Unavailable"
    assert format_financial(float("nan")) == "Unavailable"
    assert format_financial(-1_250_000_000) == "-$1.25B"
    assert format_percentage(None) == "Unavailable"
    assert format_percentage(3.7485) == "3.75%"


@pytest.mark.artifacts
def test_verified_workspace_artifacts_load_with_expected_milestone_counts(artifacts_root):
    data = load_dashboard_data(artifacts_root / "analytics", artifacts_root / "quality")

    assert len(data["ai_trajectories"]) == 159
    assert len(data["ai_growth"]) == 1272
    assert data["p5_summary"]["overall_status"] == "PASS"
    counts = data["p5_summary"]["counts"]
    # The summary must agree with the findings file it summarises.
    assert counts == data["p5_findings"]["category"].value_counts().reindex(list(counts), fill_value=0).to_dict()
    assert counts["PASS"] >= 33
    assert (counts["EXPECTED SPARSITY"], counts["WARNING"], counts["FAILURE"]) == (11, 0, 0)


@pytest.mark.artifacts
def test_budget_section_discloses_unavailable_budget_data(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_financial_performance").click().run()

    assert not app.exception
    assert any("No budget or synthetic operational dataset is present" in notice.value for notice in app.info)


@pytest.mark.artifacts
def test_dashboard_period_filter_includes_late_p6_trajectory_period(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_company_analysis").click().run()

    assert app.date_input[0].value[1] == date(2026, 5, 31)


@pytest.mark.artifacts
def test_all_sidebar_navigation_destinations_render(dashboard_env):
    pages = {
        "Company Analysis": "Company Analysis",
        "Financial Performance": "Financial Performance",
        "Cash Flow": "Cash Flow",
        "AI-Era Analysis": "AI-Era Financial Analysis",
        "Data Explorer": "Data Explorer",
        "Fact Provenance": "Fact Provenance",
        "Data Quality": "Data Quality",
        "Methodology": "Methodology",
        "About FinSight": "About FinSight",
    }
    for page, expected_title in pages.items():
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        key = "nav_" + page.lower().replace(" ", "_").replace("&", "and").replace("-", "_")
        app.button(key=key).click().run()
        assert not app.exception, (page, [item.message for item in app.exception])
        assert app.title[0].value == expected_title


@pytest.mark.artifacts
def test_dark_mode_is_default_and_light_mode_toggle_persists(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert app.toggle[0].value is True
    assert any("#0a0e16" in item.value for item in app.markdown)

    app.toggle[0].set_value(False)
    app.run()

    assert app.toggle[0].value is False
    assert any("#f5f7fb" in item.value for item in app.markdown)
    assert not any("#0a0e16" in item.value for item in app.markdown)


@pytest.mark.artifacts
def test_data_quality_page_displays_verified_counts(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_data_quality").click().run()

    findings = pd.read_csv(dashboard_env / "quality" / "p5_findings.csv")
    expected = findings["category"].value_counts()
    values = {metric.label: metric.value for metric in app.metric}
    assert values["PASS"] == str(expected.get("PASS", 0))
    assert values["Expected sparsity"] == str(expected.get("EXPECTED SPARSITY", 0))
    assert values["Warnings"] == "0"
    assert values["Failures"] == "0"


@pytest.mark.artifacts
def test_home_links_to_methodology(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="home_methodology").click().run()

    assert app.title[0].value == "Methodology"
    assert not app.exception


@pytest.mark.artifacts
def test_company_analysis_company_and_date_filters_use_reported_period_end(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_company_analysis").click().run()
    app.selectbox[0].set_value("NVIDIA CORP")
    app.date_input[0].set_value((date(2023, 1, 1), date(2024, 1, 31)))
    app.run()

    assert not app.exception
    assert any("CIK 1045810" in item.value for item in app.caption)
    assert any("2023-04-30 to 2023-10-31" in item.value for item in app.caption)
    assert any("FY2024 Q3 (2023-10-31)" in item.value for item in app.caption)


@pytest.mark.artifacts
def test_data_explorer_missing_mode_shows_coverage_not_fabricated_facts(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_data_explorer").click().run()
    availability = next(widget for widget in app.segmented_control if widget.label == "Availability")
    availability.set_value("Missing")
    app.run()

    assert not app.exception
    assert any("P5 aggregate counts" in item.value for item in app.markdown)


@pytest.mark.artifacts
def test_home_headline_numbers_are_derived_from_artifacts(dashboard_env):
    observations = pd.read_csv(dashboard_env / "analytics" / "company_kpi_observations.csv", dtype={"cik": str})
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    shown = {metric.label: metric.value for metric in app.metric}
    assert shown["Public companies"] == str(observations["cik"].nunique())
    assert shown["Normalized facts"] == f"{len(observations):,}"


@pytest.mark.artifacts
def test_provenance_page_rechecks_a_derived_quarter_and_links_to_edgar(dashboard_env):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_fact_provenance").click().run()
    app.selectbox(key="prov_company").set_value("APPLE INC").run()
    app.selectbox(key="prov_metric").set_value("OPERATING_CASH_FLOW").run()
    period = app.selectbox(key="prov_period")
    target = next(option for option in period.options if "2023-03-31" in option)
    period.set_value(target).run()

    assert not app.exception
    assert any("matches the stored value" in message.value for message in app.success)
    links = " ".join(block.value for block in app.markdown)
    assert "https://www.sec.gov/Archives/edgar/data/320193/" in links


@pytest.mark.postgres
def test_every_page_renders_from_a_fresh_synthetic_pipeline_run(
    pg_engine, synthetic_sec_root, tmp_path, isolated_settings
):
    from dataclasses import replace

    from finsight.pipeline import STAGES, run_pipeline
    from finsight.settings import load_settings
    from tests.conftest import TEST_DATABASE_URL
    from tests.sec_fixtures import SYNTHETIC_COMPANIES

    data_dir = tmp_path / "data"
    settings = load_settings({"FINSIGHT_SEC_ROOT": str(synthetic_sec_root), "FINSIGHT_DATA_DIR": str(data_dir)})
    settings = replace(settings, companies=SYNTHETIC_COMPANIES, database_url=TEST_DATABASE_URL)
    assert run_pipeline(settings, list(STAGES))["status"] == "succeeded"

    isolated_settings.setenv("FINSIGHT_DATA_DIR", str(data_dir))
    for group_pages in (
        "home",
        "company_analysis",
        "financial_performance",
        "cash_flow",
        "ai_era_analysis",
        "data_explorer",
        "fact_provenance",
        "data_quality",
        "methodology",
        "about_finsight",
    ):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        app.button(key=f"nav_{group_pages}").click().run()
        assert not app.exception, (group_pages, [item.message for item in app.exception])
