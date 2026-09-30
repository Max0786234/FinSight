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


def test_verified_workspace_artifacts_load_with_expected_milestone_counts():
    data = load_dashboard_data(ROOT / "data" / "analytics", ROOT / "data" / "quality")

    assert len(data["ai_trajectories"]) == 159
    assert len(data["ai_growth"]) == 1272
    assert data["p5_summary"]["overall_status"] == "PASS"
    assert data["p5_summary"]["counts"] == {
        "PASS": 33,
        "EXPECTED SPARSITY": 11,
        "WARNING": 0,
        "FAILURE": 0,
    }


def test_budget_section_discloses_unavailable_budget_data():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_financial_performance").click().run()

    assert not app.exception
    assert any(
        "No budget or synthetic operational dataset is present" in notice.value
        for notice in app.info
    )


def test_dashboard_period_filter_includes_late_p6_trajectory_period():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_company_analysis").click().run()

    assert app.date_input[0].value[1] == date(2026, 5, 31)


def test_all_sidebar_navigation_destinations_render():
    pages = {
        "Company Analysis": "Company Analysis",
        "Financial Performance": "Financial Performance",
        "Cash Flow": "Cash Flow",
        "AI-Era Analysis": "AI-Era Financial Analysis",
        "Data Explorer": "Data Explorer",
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


def test_dark_mode_toggle_persists_and_updates_theme_styles():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert any("#f7f8fa" in item.value for item in app.markdown)

    app.toggle[0].set_value(True)
    app.run()

    assert app.toggle[0].value is True
    assert any("#0b1220" in item.value for item in app.markdown)
    assert any("#111827" in item.value for item in app.markdown)


def test_data_quality_page_displays_verified_counts():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_data_quality").click().run()

    values = {metric.label: metric.value for metric in app.metric}
    assert values["PASS"] == "33"
    assert values["Expected sparsity"] == "11"
    assert values["Warnings"] == "0"
    assert values["Failures"] == "0"


def test_home_links_to_methodology():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="home_methodology").click().run()

    assert app.title[0].value == "Methodology"
    assert not app.exception


def test_company_analysis_company_and_date_filters_use_reported_period_end():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_company_analysis").click().run()
    app.selectbox[0].set_value("NVIDIA CORP")
    app.date_input[0].set_value((date(2023, 1, 1), date(2024, 1, 31)))
    app.run()

    assert not app.exception
    assert any("CIK 1045810" in item.value for item in app.caption)
    assert any("2023-04-30 to 2023-10-31" in item.value for item in app.caption)
    assert any("FY2024 Q3 (2023-10-31)" in item.value for item in app.caption)


def test_data_explorer_missing_mode_shows_coverage_not_fabricated_facts():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.button(key="nav_data_explorer").click().run()
    availability = next(widget for widget in app.segmented_control if widget.label == "Availability")
    availability.set_value("Missing")
    app.run()

    assert not app.exception
    assert any("P5 aggregate counts" in item.value for item in app.markdown)