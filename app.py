from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from html import escape
from typing import cast

import pandas as pd
import plotly.express as px
import streamlit as st

from finsight.dashboard_data import (
    DashboardDataError,
    coverage_summary,
    filter_periods,
    format_financial,
    format_percentage,
    load_dashboard_data,
    load_provenance_facts,
    period_label,
)
from finsight.services import DERIVATIONS, InvalidRequestError, edgar_filing_index_url
from finsight.settings import get_settings

SETTINGS = get_settings()
ANALYTICS_DIR = SETTINGS.analytics_dir
QUALITY_DIR = SETTINGS.quality_dir
PROCESSED_DIR = SETTINGS.processed_dir
NAVIGATION = {
    "HOME": ("Home",),
    "ANALYZE": ("Company Analysis", "Financial Performance", "Cash Flow", "AI-Era Analysis"),
    "DATA": ("Data Explorer", "Fact Provenance", "Data Quality"),
    "DOCUMENTATION": ("Methodology", "About FinSight"),
}
AI_METRICS = {
    "Revenue": ("revenue", "REVENUE", "FLOW"),
    "Operating income": ("operating_income", "OPERATING_INCOME", "FLOW"),
    "Net income": ("net_income", "NET_INCOME", "FLOW"),
    "Operating cash flow": ("operating_cash_flow", "OPERATING_CASH_FLOW", "FLOW"),
    "Capital expenditures": ("capex", "CAPEX", "FLOW"),
    "Research and development": ("r_and_d", "R_AND_D", "FLOW"),
    "Operating margin": ("operating_margin_pct", "OPERATING_MARGIN_PCT", "MARGIN"),
    "Net margin": ("net_margin_pct", "NET_MARGIN_PCT", "MARGIN"),
}
THEMES = {
    "light": {
        "background": "#f7f8fa",
        "surface": "#ffffff",
        "sidebar": "#f0f2f5",
        "text": "#111827",
        "muted": "#667085",
        "accent": "#486581",
        "accent_soft": "#e8edf2",
        "border": "#e4e7ec",
        "grid": "#e9edf2",
        "positive": "#3f765b",
        "warning_bg": "#fbf2df",
        "warning_text": "#694f1e",
        "palette": ["#486581", "#a15c52", "#a17b43", "#557761", "#69768c", "#7b91a6"],
    },
    "dark": {
        "background": "#0b1220",
        "surface": "#111827",
        "sidebar": "#101a2b",
        "text": "#f8fafc",
        "muted": "#98a2b3",
        "accent": "#7c9ab8",
        "accent_soft": "#1d2b3f",
        "border": "#263244",
        "grid": "#263244",
        "positive": "#86ad96",
        "warning_bg": "#382f22",
        "warning_text": "#e7c98a",
        "palette": ["#7c9ab8", "#c07a70", "#c09b62", "#7fa188", "#9aa5bc", "#87a4bf"],
    },
}


st.set_page_config(page_title="FinSight | Financial Intelligence", page_icon="F", layout="wide")
st.session_state.setdefault("dark_mode", False)


def _apply_theme(theme: Mapping[str, object]) -> None:
    st.markdown(
        f"""
        <style>
          :root {{ color-scheme: {"dark" if st.session_state["dark_mode"] else "light"}; }}
          .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{ background: {theme["background"]}; color: {theme["text"]}; }}
          header[data-testid="stHeader"] {{ height: 2.7rem; background: {theme["background"]}; }}
          [data-testid="stToolbar"], .stDeployButton, #MainMenu, footer {{ visibility: hidden; display: none; }}
          section[data-testid="stSidebar"] {{ width: 258px !important; min-width: 258px !important; background: {theme["sidebar"]}; border-right: 1px solid {theme["border"]}; }}
          [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{ gap: 0.38rem; }}
          .block-container {{ width: min(100% - 3rem, 1340px); max-width: 1340px; margin-inline: auto; padding: 0.65rem 0 2.5rem; }}
          h1, h2, h3, h4, p, li, label, [data-testid="stWidgetLabel"] {{ color: {theme["text"]}; letter-spacing: 0; }}
          h1 {{ font-size: 1.8rem; line-height: 1.2; margin: 0.2rem 0 0.35rem; }}
          h2 {{ font-size: 1.2rem; line-height: 1.3; margin: 0; }}
          h3 {{ font-size: 0.95rem; line-height: 1.35; margin: 0; }}
          [data-testid="stSubheader"] {{ margin: 1.35rem 0 0.7rem; }}
          .finsight-kicker {{ color: {theme["muted"]}; font-size: 0.68rem; font-weight: 700; text-transform: uppercase; margin-bottom: 0.35rem; }}
          .finsight-subtitle {{ color: {theme["muted"]}; font-size: 0.92rem; margin: 0 0 0.9rem; }}
          .finsight-small {{ color: {theme["muted"]}; font-size: 0.78rem; line-height: 1.45; margin: 0.3rem 0 0.55rem; }}
          .fs-rule {{ border: 0; border-top: 1px solid {theme["border"]}; margin: 0.85rem 0; }}
          .fs-topbar {{ display: flex; align-items: center; justify-content: space-between; gap: 1rem; min-height: 42px; border-bottom: 1px solid {theme["border"]}; margin-bottom: 1.2rem; color: {theme["muted"]}; font-size: 0.72rem; font-weight: 650; letter-spacing: 0; text-transform: uppercase; }}
          .fs-topbar-context {{ color: {theme["muted"]}; font-size: 0.76rem; text-align: right; }}
          .fs-panel {{ background: {theme["surface"]}; border: 1px solid {theme["border"]}; border-radius: 8px; padding: 1rem 1.1rem 0.8rem; min-width: 0; height: 100%; }}
          .fs-panel-title {{ color: {theme["text"]}; font-size: 0.88rem; font-weight: 650; margin: 0 0 0.15rem; }}
          .fs-panel-detail {{ color: {theme["muted"]}; font-size: 0.73rem; line-height: 1.4; margin: 0 0 0.55rem; }}
          .fs-flow-arrow {{ color: {theme["accent"]}; text-align: center; font-size: 1rem; line-height: 1; margin: 0.25rem 0; }}
          [data-testid="stMetric"] {{ background: {theme["surface"]}; border: 1px solid {theme["border"]}; border-radius: 6px; padding: 0.55rem 0.75rem; min-height: 84px; display: flex; flex-direction: column; justify-content: center; }}
          [data-testid="stMetricLabel"] p {{ color: {theme["muted"]}; font-size: 0.7rem; }}
          [data-testid="stMetricValue"] {{ color: {theme["text"]}; font-size: 1.3rem; }}
          [data-testid="stVerticalBlockBorderWrapper"] {{ border-color: {theme["border"]}; border-radius: 8px; background: {theme["surface"]}; }}
          [data-baseweb="select"] > div, [data-baseweb="input"] > div, [data-testid="stDateInput"] input {{ background: {theme["surface"]}; color: {theme["text"]}; border-color: {theme["border"]}; }}
          [data-baseweb="popover"] {{ background: {theme["surface"]}; }}
          [data-testid="stAlert"] {{ background: {theme["warning_bg"]}; color: {theme["warning_text"]}; border: 1px solid {theme["border"]}; }}
          .stButton > button {{ border-radius: 5px; border-color: transparent; color: {theme["text"]}; background: transparent; text-align: left; padding: 0.35rem 0.6rem; min-height: 2rem; font-size: 0.84rem; }}
          .stButton > button:hover {{ border-color: {theme["border"]}; color: {theme["accent"]}; background: {theme["accent_soft"]}; }}
          .stButton > button[kind="primary"] {{ color: {theme["text"]}; background: {theme["accent_soft"]}; border-left: 3px solid {theme["accent"]}; font-weight: 650; }}
          [data-testid="stDataFrame"] {{ border: 1px solid {theme["border"]}; border-radius: 6px; }}
          [data-testid="stPlotlyChart"] {{ border-radius: 5px; }}
          [data-testid="stExpander"] {{ border-color: {theme["border"]}; }}
          [data-testid="stCaptionContainer"] {{ color: {theme["muted"]}; }}
          .fs-table-wrap {{ max-height: 34rem; overflow: auto; border: 1px solid {theme["border"]}; border-radius: 6px; background: {theme["surface"]}; }}
          table.fs-table {{ width: 100%; border-collapse: collapse; color: {theme["text"]}; font-size: 0.78rem; }}
          .fs-table th {{ position: sticky; top: 0; z-index: 1; text-align: left; background: {theme["sidebar"]}; color: {theme["text"]}; font-weight: 650; }}
          .fs-table th, .fs-table td {{ padding: 0.48rem 0.62rem; border-bottom: 1px solid {theme["border"]}; white-space: nowrap; }}
          .fs-table tr:nth-child(even) td {{ background: {theme["background"]}; }}
          .fs-card-title {{ font-weight: 650; margin-bottom: 0.3rem; }}
          @media (max-width: 1000px) {{ .block-container {{ width: min(100% - 2rem, 100%); }} section[data-testid="stSidebar"] {{ width: 230px !important; min-width: 230px !important; }} }}
          @media (max-width: 760px) {{ .block-container {{ width: calc(100% - 1.4rem); padding: 0.45rem 0 1.5rem; }} h1 {{ font-size: 1.55rem; }} [data-testid="stMetricValue"] {{ font-size: 1.08rem; }} .fs-panel {{ padding: 0.75rem; }} }}
        </style>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data(ttl=600, show_spinner="Loading verified analytics...")
def _load_data() -> dict[str, object]:
    return load_dashboard_data(ANALYTICS_DIR, QUALITY_DIR)


def _table(data: Mapping[str, object], key: str) -> pd.DataFrame:
    return cast(pd.DataFrame, data[key])


def _render_table(frame: pd.DataFrame, *, max_height: str = "34rem") -> None:
    if frame.empty:
        st.info("No records match the current filters.")
        return
    table_html = frame.to_html(index=False, escape=True, classes="fs-table", border=0)
    st.markdown(
        f'<div class="fs-table-wrap" style="max-height:{max_height}">{table_html}</div>',
        unsafe_allow_html=True,
    )


@contextmanager
def _panel(title: str, detail: str = "") -> Iterator[None]:
    with st.container(border=True):
        st.markdown(f'<p class="fs-panel-title">{escape(title)}</p>', unsafe_allow_html=True)
        if detail:
            st.markdown(f'<p class="fs-panel-detail">{escape(detail)}</p>', unsafe_allow_html=True)
        yield


def _chart_panel(
    frame: pd.DataFrame,
    column: str,
    title: str,
    detail: str,
    *,
    percent: bool = False,
    percentage_points: bool = False,
    color_column: str | None = None,
    height: int = 330,
    footnote: str = "",
) -> None:
    with _panel(title, detail):
        _chart(
            frame,
            column,
            title,
            percent=percent,
            percentage_points=percentage_points,
            color_column=color_column,
            height=height,
        )
        if footnote:
            st.caption(footnote)


def _page_date_range(key: str, minimum: date, maximum: date) -> tuple[date, date]:
    value = st.date_input(
        "Period end",
        value=(minimum, maximum),
        min_value=minimum,
        max_value=maximum,
        key=f"period_{key}",
    )
    if isinstance(value, tuple) and len(value) == 2:
        return value[0], value[1]
    return value, value


def _topbar(page: str) -> None:
    group = next((name for name, pages in NAVIGATION.items() if page in pages), "HOME")
    left, right = st.columns([10, 1])
    with left:
        st.markdown(
            f'<div class="fs-topbar"><span>{escape(group)} / {escape(page)}</span>'
            '<span class="fs-topbar-context">SEC XBRL · 12 PUBLIC COMPANIES</span></div>',
            unsafe_allow_html=True,
        )
    with right:
        st.toggle("Dark mode", key="dark_mode", label_visibility="collapsed")


def _page_header(title: str, subtitle: str, eyebrow: str) -> None:
    st.markdown(f'<p class="finsight-kicker">{escape(eyebrow)}</p>', unsafe_allow_html=True)
    st.title(title)
    st.markdown(f'<p class="finsight-subtitle">{escape(subtitle)}</p>', unsafe_allow_html=True)


def _metric_name(code: str) -> str:
    return {
        "REVENUE": "Revenue",
        "OPERATING_INCOME": "Operating income",
        "NET_INCOME": "Net income",
        "OPERATING_MARGIN_PCT": "Operating margin",
        "NET_MARGIN_PCT": "Net margin",
        "OPERATING_CASH_FLOW": "Operating cash flow",
        "CAPEX": "Capital expenditure",
        "R_AND_D": "Research and development",
        "CASH": "Cash and cash equivalents",
        "TOTAL_ASSETS": "Total assets",
        "TOTAL_LIABILITIES": "Total liabilities",
    }.get(code, code.replace("_", " ").title())


def _navigate(page: str) -> None:
    st.session_state["page"] = page


def _chart(
    frame: pd.DataFrame,
    column: str,
    title: str,
    *,
    percent: bool = False,
    percentage_points: bool = False,
    color_column: str | None = None,
    height: int = 330,
) -> None:
    if frame.empty or column not in frame.columns:
        st.info("No observations are available for this selection.")
        return
    chart_frame = frame.copy()
    chart_frame[column] = pd.to_numeric(chart_frame[column], errors="coerce")
    if chart_frame[column].notna().sum() == 0:
        st.info("This metric is unavailable for the selected companies and period.")
        return

    scale = 1 if percent or percentage_points else 1_000_000_000
    chart_frame["chart_value"] = chart_frame[column] / scale
    hover_columns = [name for name in ("fiscal_year", "fiscal_quarter", "metric_code") if name in chart_frame.columns]
    active_theme = THEMES["dark" if st.session_state.get("dark_mode") else "light"]
    figure = px.line(
        chart_frame,
        x="period_end",
        y="chart_value",
        color=color_column or ("company" if "company" in chart_frame.columns else None),
        markers=True,
        hover_data=hover_columns,
        title=None,
        labels={
            "period_end": "Actual period end",
            "chart_value": "Percent" if percent else "USD billions",
            "company": "Company",
        },
        color_discrete_sequence=active_theme["palette"],
    )
    figure.update_traces(
        connectgaps=False,
        line={"width": 2.5},
        hovertemplate=(
            "%{x|%b %d, %Y}<br>%{fullData.name}: %{y:,.2f} pp<extra></extra>"
            if percentage_points
            else "%{x|%b %d, %Y}<br>%{fullData.name}: %{y:,.2f}%<extra></extra>"
            if percent
            else "%{x|%b %d, %Y}<br>%{fullData.name}: $%{y:,.2f}B<extra></extra>"
        ),
    )
    figure.update_layout(
        template={
            "layout": {
                "paper_bgcolor": active_theme["surface"],
                "plot_bgcolor": active_theme["surface"],
                "font": {"family": "Aptos, Segoe UI, sans-serif", "color": active_theme["text"]},
                "colorway": active_theme["palette"],
                "xaxis": {"gridcolor": active_theme["grid"], "linecolor": active_theme["border"]},
                "yaxis": {"gridcolor": active_theme["grid"], "linecolor": active_theme["border"]},
            }
        },
        height=height,
        margin={"l": 8, "r": 8, "t": 12, "b": 8},
        paper_bgcolor=active_theme["surface"],
        plot_bgcolor=active_theme["surface"],
        legend_title_text="",
        legend={"orientation": "h", "y": 1.02, "x": 0, "yanchor": "bottom"},
        hovermode="x unified",
        font={"family": "Aptos, Segoe UI, sans-serif", "color": active_theme["text"]},
        xaxis={"title": "Actual period end", "gridcolor": active_theme["grid"]},
        yaxis={
            "title": "Percentage points" if percentage_points else "Percent" if percent else "USD billions",
            "ticksuffix": " pp" if percentage_points else "%" if percent else "B",
            "tickprefix": "" if percent or percentage_points else "$",
            "gridcolor": active_theme["grid"],
        },
    )
    st.plotly_chart(figure, width="stretch", theme=None, config={"displayModeBar": False, "responsive": True})


def _company_rows(
    data: Mapping[str, object],
    key: str,
    companies: list[str],
    start: date,
    end: date,
) -> pd.DataFrame:
    return filter_periods(_table(data, key), companies, start, end)


def _metric_value(row: pd.Series | None, key: str, *, percentage: bool = False) -> str:
    value = None if row is None else row.get(key)
    return format_percentage(value) if percentage else format_financial(value)


def _show_home(data: Mapping[str, object]) -> None:
    _page_header(
        "Financial Intelligence & Operations Analytics",
        "SEC-based analytics for company performance, profitability, cash flow and financial trends.",
        "FIN|SIGHT",
    )
    st.write(
        "FinSight transforms SEC XBRL financial filings into standardized quarterly data and analytical views for exploring company performance."
    )

    st.subheader("Data coverage")
    coverage = coverage_summary(dict(data))
    coverage_metrics = [
        ("Public companies", str(coverage["companies"]), "SEC filers in the loaded artifacts"),
        (
            "Period ends",
            f"{coverage['first_period_end']:%b %Y} – {coverage['last_period_end']:%b %Y}",
            f"{coverage['periods']} company fiscal periods",
        ),
        ("Normalized facts", f"{coverage['facts']:,}", "P2 standardized records"),
        ("Standardized metrics", str(coverage["metrics"]), "Mapped financial concepts"),
    ]
    columns = st.columns(4)
    for column, (label, value, context) in zip(columns, coverage_metrics):
        column.metric(label, value, help=context)
    st.caption(
        "Source: public SEC XBRL filings. Reported financial values remain distinct from project-generated presentation summaries."
    )

    st.subheader("How FinSight works")
    st.markdown(
        "The pipeline preserves source facts, validates normalized records, and adds presentation layers without silently filling missing values."
    )
    steps = [
        ("SEC XBRL", "Company-submitted financial facts and metadata."),
        ("Extract", "Quarterly datasets linked by accession and tag."),
        ("Normalize", "Selected concepts mapped to company-period metrics."),
        ("Validate", "Source, chronology, completeness and outputs checked."),
        ("PostgreSQL", "Normalized facts and relational views."),
        ("Analytics", "P3 SQL, P4 KPI and P6 descriptive outputs."),
        ("Dashboard", "P7 interactive presentation of verified artifacts."),
    ]
    for offset in (0, 4):
        columns = st.columns(4)
        for column, (name, detail) in zip(columns, steps[offset : offset + 4]):
            with column:
                with st.container(border=True):
                    st.markdown(f'<p class="finsight-kicker">{escape(name)}</p>', unsafe_allow_html=True)
                    st.markdown(f'<p class="fs-card-title">{escape(detail)}</p>', unsafe_allow_html=True)
    st.button("Read the methodology", key="home_methodology", on_click=_navigate, args=("Methodology",))

    st.subheader("Explore FinSight")
    destinations = [
        ("Company Analysis", "Trace one issuer’s reported revenue, income, margins and growth."),
        ("Financial Performance", "Compare reported financial measures and available growth periods."),
        ("Cash Flow", "Review operating cash flow, capital expenditure and cash balances."),
        ("AI-Era Analysis", "Explore descriptive financial changes during the post-2023 period."),
        ("Data Explorer", "Filter and inspect normalized source observations and provenance."),
        ("Fact Provenance", "Trace one number back to the SEC filings and the arithmetic behind it."),
        ("Data Quality", "Review the P5 validation outcome and source coverage."),
    ]
    for offset in (0, 3, 6):
        columns = st.columns(3)
        for column, (page, detail) in zip(columns, destinations[offset : offset + 3]):
            with column:
                with st.container(border=True):
                    st.markdown(f'<p class="fs-card-title">{escape(page)}</p>', unsafe_allow_html=True)
                    st.markdown(f'<p class="finsight-small">{escape(detail)}</p>', unsafe_allow_html=True)
                    st.button("Open", key=f"home_open_{page}", on_click=_navigate, args=(page,))

    st.subheader("Important analytical notes")
    notes = [
        ("Source fidelity", "Financial facts originate from public SEC filings."),
        ("Missing data", "Unavailable observations remain missing; Q4 flows are not fabricated."),
        ("Interpretation", "P6 is descriptive and does not establish AI causation."),
        ("Budget data", "No budget dataset is included, so budget-versus-actual reporting is unavailable."),
    ]
    columns = st.columns(4)
    for column, (title, note) in zip(columns, notes):
        with column:
            with st.container(border=True):
                st.markdown(f'<p class="fs-panel-title">{escape(title)}</p>', unsafe_allow_html=True)
                st.markdown(f'<p class="fs-panel-detail">{escape(note)}</p>', unsafe_allow_html=True)


def _show_company_analysis(data: Mapping[str, object], minimum: date, maximum: date) -> None:
    _page_header(
        "Company Analysis",
        "Explore reported company performance across available SEC periods.",
        "Company research",
    )
    companies = sorted(_table(data, "period_kpis")["company"].dropna().unique())
    filter_company, filter_period = st.columns([5, 7])
    with filter_company:
        selected_company = st.selectbox("Company", companies, key="performance_company")
    with filter_period:
        start, end = _page_date_range("company_analysis", minimum, maximum)
    frame = _company_rows(data, "period_kpis", [selected_company], start, end)
    if frame.empty:
        st.info("No company periods are available within the selected date range.")
        return
    latest = frame.iloc[-1]
    st.caption(
        f"CIK {latest['cik']} | {frame['period_end'].min().date()} to "
        f"{frame['period_end'].max().date()} | SEC-reported financial actuals"
    )
    latest_specs = [
        ("Revenue", _metric_value(latest, "revenue")),
        ("Operating income", _metric_value(latest, "operating_income")),
        ("Net income", _metric_value(latest, "net_income")),
        ("Operating margin", _metric_value(latest, "operating_margin_pct", percentage=True)),
        ("Net margin", _metric_value(latest, "net_margin_pct", percentage=True)),
    ]
    columns = st.columns([3, 3, 3, 3, 3], gap="small")
    for column, (label, value) in zip(columns, latest_specs):
        column.metric(label, value, help="Unavailable indicates that no value was reported for the selected period.")
    st.caption(f"Latest available company period: {period_label(latest)}")

    revenue_col, summary_col = st.columns([8, 4], gap="medium")
    with revenue_col:
        _chart_panel(
            frame,
            "revenue",
            "Revenue trajectory",
            "Reported revenue by period_end; SEC fiscal labels are not chronological keys.",
            footnote="Source: P4 company-period KPI export. Values are shown in USD billions.",
        )
    with summary_col:
        with _panel("Latest KPI snapshot", "Latest available date is selected independently for each metric."):
            summary = _table(data, "company_summary")
            summary = summary.loc[summary["company"].eq(selected_company)].copy()
            summary = summary.loc[summary["latest_period_end"].between(pd.Timestamp(start), pd.Timestamp(end))]
            if summary.empty:
                st.info("No latest summary values fall within this period filter.")
            else:
                summary["Metric"] = summary["metric_code"].map(_metric_name)
                summary["Value"] = summary["latest_value"].map(format_financial)
                summary["Period end"] = summary["latest_period_end"].dt.strftime("%Y-%m-%d")
                _render_table(summary[["Metric", "Value", "Period end"]], max_height="20rem")

    st.subheader("Income and profitability")
    income_col, margin_col = st.columns([6, 6], gap="medium")
    with income_col:
        with _panel(
            "Operating and net income", "Quarterly reported income values; gaps reflect unavailable SEC observations."
        ):
            income = frame.melt(
                id_vars=["company", "period_end", "fiscal_year", "fiscal_quarter"],
                value_vars=["operating_income", "net_income"],
                var_name="metric_code",
                value_name="income_value",
            )
            income["metric_label"] = income["metric_code"].map(
                {"operating_income": "Operating income", "net_income": "Net income"}
            )
            _chart(income, "income_value", "Income", color_column="metric_label")
    with margin_col:
        with _panel("Margins", "P3-computed margin values preserved in the P4 export."):
            margins = frame.melt(
                id_vars=["company", "period_end", "fiscal_year", "fiscal_quarter"],
                value_vars=["operating_margin_pct", "net_margin_pct"],
                var_name="metric_code",
                value_name="margin_value",
            )
            margins["metric_label"] = margins["metric_code"].map(
                {"operating_margin_pct": "Operating margin", "net_margin_pct": "Net margin"}
            )
            _chart(margins, "margin_value", "Margins", percent=True, color_column="metric_label")

    st.subheader("Growth comparisons")
    growth = _company_rows(data, "growth", [selected_company], start, end)
    growth = growth.loc[growth["metric_code"].isin(["REVENUE", "OPERATING_INCOME", "NET_INCOME"])]
    if growth.empty:
        st.info("No P4 growth comparisons are available for this selection.")
    else:
        growth["metric_label"] = growth["metric_code"].map(_metric_name)
        qoq_col, yoy_col = st.columns([6, 6], gap="medium")
        with qoq_col:
            _chart_panel(
                growth,
                "qoq_growth_pct",
                "Quarter-over-quarter change",
                "Reported metric change versus the available prior period.",
                percent=True,
                color_column="metric_label",
            )
        with yoy_col:
            _chart_panel(
                growth,
                "yoy_growth_pct",
                "Year-over-year change",
                "Reported metric change versus the comparable available period.",
                percent=True,
                color_column="metric_label",
            )
    with _panel("How to read this page", "Source and calculation notes"):
        st.write(
            "Revenue and income values are reported SEC facts. Margins and growth measures come from existing P3/P4 outputs. Period order uses actual period_end dates; fiscal labels are retained as reported."
        )


def _show_financial_performance(data: Mapping[str, object], minimum: date, maximum: date) -> None:
    _page_header(
        "Financial Performance",
        "Reported revenue, growth and profitability across selected companies.",
        "Financial analysis",
    )
    available_companies = sorted(_table(data, "period_kpis")["company"].dropna().unique())
    filter_companies, filter_period = st.columns([7, 5])
    with filter_companies:
        selected_companies = st.multiselect(
            "Selected companies",
            available_companies,
            default=available_companies[:4],
            key="financial_companies",
        )
    with filter_period:
        start, end = _page_date_range("financial_performance", minimum, maximum)
    if not selected_companies:
        st.info("Choose at least one company to compare financial performance.")
        return

    financials = _company_rows(data, "profitability", selected_companies, start, end)
    latest_by_company = financials.sort_values("period_end", kind="mergesort").groupby("company", sort=False).tail(1)
    headline_company = st.selectbox("KPI reference company", selected_companies, key="financial_headline_company")
    headline_rows = latest_by_company.loc[latest_by_company["company"].eq(headline_company)]
    if headline_rows.empty:
        st.info("No KPI observations for the reference company in this date range.")
        return
    headline = headline_rows.iloc[0]
    kpis = [
        ("Revenue", _metric_value(headline, "revenue")),
        ("Operating income", _metric_value(headline, "operating_income")),
        ("Net income", _metric_value(headline, "net_income")),
        ("Operating margin", _metric_value(headline, "operating_margin_pct", percentage=True)),
        ("Net margin", _metric_value(headline, "net_margin_pct", percentage=True)),
    ]
    columns = st.columns([3, 3, 3, 3, 3], gap="small")
    for column, (label, value) in zip(columns, kpis):
        column.metric(label, value)
    st.caption(
        f"KPI reference: {headline_company} · {period_label(headline)}. Other chart series follow each company’s observed dates."
    )

    revenue_col, snapshot_col = st.columns([8, 4], gap="medium")
    with revenue_col:
        _chart_panel(
            financials,
            "revenue",
            "Revenue trajectory",
            "Reported revenue across selected companies; series gaps remain visible.",
        )
    with snapshot_col:
        with _panel("Latest profitability snapshot", "Latest available period per selected company."):
            snapshot = latest_by_company[
                ["company", "period_end", "revenue", "operating_margin_pct", "net_margin_pct"]
            ].copy()
            snapshot["period_end"] = snapshot["period_end"].dt.strftime("%Y-%m-%d")
            snapshot["revenue"] = snapshot["revenue"].map(format_financial)
            for metric in ("operating_margin_pct", "net_margin_pct"):
                snapshot[metric] = snapshot[metric].map(format_percentage)
            snapshot = snapshot.rename(
                columns={
                    "company": "Company",
                    "period_end": "Period end",
                    "revenue": "Revenue",
                    "operating_margin_pct": "Operating margin",
                    "net_margin_pct": "Net margin",
                }
            )
            _render_table(snapshot, max_height="19rem")

    growth = _company_rows(data, "growth", selected_companies, start, end)
    growth = growth.loc[growth["metric_code"].eq("REVENUE")].copy()
    comparison_period = st.segmented_control(
        "Revenue growth period",
        ["QoQ", "YoY"],
        default="QoQ",
        key="financial_revenue_comparison",
    )
    revenue_growth_column = "qoq_growth_pct" if comparison_period == "QoQ" else "yoy_growth_pct"
    margins = _company_rows(data, "profitability", selected_companies, start, end)
    growth_col, operating_col = st.columns([6, 6], gap="medium")
    with growth_col:
        _chart_panel(
            growth,
            revenue_growth_column,
            f"Revenue growth ({comparison_period})",
            "Reported revenue change versus the selected available comparison period.",
            percent=True,
        )
    with operating_col:
        _chart_panel(
            financials,
            "operating_income",
            "Operating income",
            "Reported operating income by actual period end.",
        )

    net_income_col, operating_margin_col = st.columns([6, 6], gap="medium")
    with net_income_col:
        _chart_panel(
            financials,
            "net_income",
            "Net income",
            "Reported net income by actual period end.",
        )
    with operating_margin_col:
        _chart_panel(
            margins,
            "operating_margin_pct",
            "Operating margin",
            "P3-computed margin preserved in the P4 output.",
            percent=True,
        )

    net_margin_col, compare_col = st.columns([6, 6], gap="medium")
    with net_margin_col:
        _chart_panel(
            margins,
            "net_margin_pct",
            "Net margin",
            "P3-computed margin preserved in the P4 output.",
            percent=True,
        )
    with compare_col:
        with _panel("Distribution of observed changes", "Available YoY revenue comparisons by company; not a ranking."):
            changes = growth.dropna(subset=["yoy_growth_pct"])
            if changes.empty:
                st.info("No comparable YoY revenue observations are available for this selection.")
            else:
                theme = THEMES["dark" if st.session_state["dark_mode"] else "light"]
                figure = px.strip(
                    changes,
                    x="company",
                    y="yoy_growth_pct",
                    color="company",
                    hover_data=["period_end", "fiscal_quarter"],
                    labels={"company": "Company", "yoy_growth_pct": "YoY change (%)"},
                    color_discrete_sequence=theme["palette"],
                )
                figure.update_layout(
                    paper_bgcolor=theme["surface"],
                    plot_bgcolor=theme["surface"],
                    font={"color": theme["text"]},
                    yaxis={"gridcolor": theme["grid"]},
                    showlegend=False,
                    height=330,
                    margin={"l": 8, "r": 8, "t": 8, "b": 8},
                )
                st.plotly_chart(
                    figure, width="stretch", theme=None, config={"displayModeBar": False, "responsive": True}
                )

    with _panel("Comparison definitions", "How to read the company comparison"):
        st.write(
            "The chart shows available company-period growth observations, not company-level winners or losers. P6 endpoint medians use one beginning-to-end observation per company; P6 QoQ/YoY medians pool available comparison rows equally. The P6 summaries retain their full documented date window."
        )
    p6_revenue = _table(data, "ai_summary").loc[_table(data, "ai_summary")["metric_code"].eq("REVENUE")].iloc[0]
    st.markdown(
        '<p class="finsight-small">P6 revenue medians · full 12-company universe · full P6 window, independent of the current company/date filter</p>',
        unsafe_allow_html=True,
    )
    p6_columns = st.columns([4, 4, 4], gap="small")
    p6_columns[0].metric(
        "Endpoint median",
        format_percentage(p6_revenue["median_company_beginning_to_end_change_pct"]),
        help="One beginning-to-end observation per company.",
    )
    p6_columns[1].metric(
        "Row-pooled QoQ median",
        format_percentage(p6_revenue["median_qoq_change_pct"]),
        help="Available comparison rows, equally weighted.",
    )
    p6_columns[2].metric(
        "Row-pooled YoY median",
        format_percentage(p6_revenue["median_yoy_change_pct"]),
        help="Available comparison rows, equally weighted.",
    )
    with st.container(border=True):
        _show_period_variance(data, selected_companies, start, end)


def _show_period_variance(data: Mapping[str, object], companies: list[str], start: date, end: date) -> None:
    st.markdown('<p class="finsight-kicker">Historical variance analysis</p>', unsafe_allow_html=True)
    st.subheader("Period-over-period variance (SEC actuals)")
    st.info(
        "No budget or synthetic operational dataset is present. The figures below compare SEC-reported actuals with prior SEC actuals; they are not budget variances."
    )
    st.caption(
        "A positive or negative change is not classified as favorable/unfavorable; that depends on the metric and business context."
    )
    variance = _company_rows(data, "variance", companies, start, end)
    metrics = sorted(variance["metric_code"].dropna().unique())
    if not metrics:
        st.info("No variance observations are available for this selection.")
        return
    selected_metric = st.selectbox("Metric", metrics, format_func=_metric_name)
    comparison = st.segmented_control(
        "Historical comparison",
        ["Previous fiscal-quarter actual", "Same fiscal quarter prior year"],
        default="Previous fiscal-quarter actual",
        key="budget_historical_comparison",
    )
    if comparison == "Previous fiscal-quarter actual":
        baseline_column = "previous_fiscal_quarter_value"
        variance_column = "variance_from_previous_quarter"
        percentage_column = "change_pct_of_previous_quarter_magnitude"
    else:
        baseline_column = "same_fiscal_quarter_prior_year_value"
        variance_column = "variance_from_prior_year"
        percentage_column = "change_pct_of_prior_year_magnitude"
    selected = variance.loc[variance["metric_code"].eq(selected_metric)].copy()
    table = selected[
        [
            "company",
            "period_end",
            "fiscal_year",
            "fiscal_quarter",
            "actual_value",
            baseline_column,
            variance_column,
            percentage_column,
        ]
    ].copy()
    for column in ("actual_value", baseline_column, variance_column):
        table[column] = table[column].map(format_financial)
    table[percentage_column] = table[percentage_column].map(format_percentage)
    table = table.rename(
        columns={
            "company": "Company",
            "period_end": "Actual period end",
            "fiscal_year": "SEC FY",
            "fiscal_quarter": "SEC quarter",
            "actual_value": "Current SEC actual",
            baseline_column: "Comparison SEC actual",
            variance_column: "Amount change",
            percentage_column: "Change (% of prior magnitude)",
        }
    )
    _render_table(table)


def _show_cash_flow(data: Mapping[str, object], minimum: date, maximum: date) -> None:
    _page_header(
        "Cash Flow",
        "Operating cash flow, capital spending and cash balances from reported SEC periods.",
        "Cash and liquidity",
    )
    companies = sorted(_table(data, "cash_flow")["company"].dropna().unique())
    filter_company, filter_period = st.columns([5, 7])
    with filter_company:
        company = st.selectbox("Company", companies, key="cash_company")
    with filter_period:
        start, end = _page_date_range("cash_flow", minimum, maximum)

    flow = _company_rows(data, "cash_flow", [company], start, end)
    cash = _company_rows(data, "cash_position", [company], start, end)
    cash = cash.loc[cash["metric_code"].eq("CASH")]
    coverage = _table(data, "company_metric_coverage")
    coverage = coverage.loc[coverage["company"].eq(company)]

    def latest_value(frame: pd.DataFrame, code: str, value_column: str) -> object:
        rows = frame.loc[frame["metric_code"].eq(code)].sort_values("period_end", kind="mergesort")
        return None if rows.empty else rows.iloc[-1][value_column]

    kpis = [
        ("Operating cash flow", format_financial(latest_value(flow, "OPERATING_CASH_FLOW", "actual_value"))),
        ("Capital expenditure", format_financial(latest_value(flow, "CAPEX", "actual_value"))),
        ("R&D", format_financial(latest_value(flow, "R_AND_D", "actual_value"))),
        ("Cash position", format_financial(latest_value(cash, "CASH", "value"))),
    ]
    columns = st.columns([3, 3, 3, 3], gap="small")
    for column, (label, value) in zip(columns, kpis):
        column.metric(
            label,
            value,
            help="Latest available observation in the selected date window; unavailable values remain blank.",
        )

    main_col, availability_col = st.columns([8, 4], gap="medium")
    with main_col:
        operating = flow.loc[flow["metric_code"].eq("OPERATING_CASH_FLOW")]
        _chart_panel(
            operating,
            "actual_value",
            "Operating cash flow trend",
            f"{company} · reported flow by actual period end.",
            footnote="Missing company-period values are not filled or synthesized.",
        )
    with availability_col:
        with _panel("Cash flow availability", "P5 coverage over the full source window."):
            selected_coverage = coverage.loc[
                coverage["metric_code"].isin(["OPERATING_CASH_FLOW", "CAPEX", "R_AND_D"])
            ].copy()
            if selected_coverage.empty:
                st.info("No coverage detail is available for this company.")
            else:
                selected_coverage["Metric"] = selected_coverage["metric_code"].map(_metric_name)
                selected_coverage["Coverage"] = selected_coverage["coverage_pct"].map(lambda value: f"{value:.2f}%")
                selected_coverage = selected_coverage.rename(
                    columns={"observed_periods": "Observed", "expected_periods": "Expected"}
                )
                _render_table(selected_coverage[["Metric", "Observed", "Expected", "Coverage"]], max_height="16rem")

    capex_col, cash_col = st.columns([6, 6], gap="medium")
    with capex_col:
        capex = flow.loc[flow["metric_code"].eq("CAPEX")]
        _chart_panel(capex, "actual_value", "Capital expenditure", f"{company} · reported CapEx flow.")
    with cash_col:
        _chart_panel(cash, "value", "Cash position", f"{company} · instant cash balance at actual period end.")

    _show_ratios(data, company, start, end)

    with _panel("Data availability", "Why some periods do not appear"):
        st.write(
            "Cash-flow metrics are not available for every company-period because SEC source coverage is uneven. FinSight preserves those missing observations rather than synthesizing values. Cash is an instant balance-sheet observation and is kept separate from flow metrics."
        )


def _show_ratios(data: Mapping[str, object], company: str, start: date, end: date) -> None:
    ratios = data.get("ratios")
    st.subheader("Free cash flow and ratios")
    if ratios is None:
        st.info("financial_ratios.csv is not in the loaded artifacts; rerun the kpis stage to produce it.")
        return
    selected = filter_periods(cast(pd.DataFrame, ratios), [company], start, end)
    fcf_col, leverage_col = st.columns([6, 6], gap="medium")
    with fcf_col:
        _chart_panel(
            selected.dropna(subset=["free_cash_flow"]),
            "free_cash_flow",
            "Free cash flow",
            f"{company} · operating cash flow - capital expenditure.",
            footnote="Shown only where both inputs exist for the same quarter; Q4 flows are not synthesized.",
        )
    with leverage_col:
        _chart_panel(
            selected.dropna(subset=["liabilities_to_assets_pct"]),
            "liabilities_to_assets_pct",
            "Liabilities to assets",
            f"{company} · total liabilities / total assets at period end.",
            percent=True,
        )
    table = selected[
        [
            "period_end",
            "fiscal_year",
            "fiscal_quarter",
            "free_cash_flow",
            "free_cash_flow_margin_pct",
            "r_and_d_intensity_pct",
            "capex_intensity_pct",
            "liabilities_to_assets_pct",
            "cash_to_liabilities_ratio",
        ]
    ].copy()
    table["free_cash_flow"] = table["free_cash_flow"].map(format_financial)
    for column in (
        "free_cash_flow_margin_pct",
        "r_and_d_intensity_pct",
        "capex_intensity_pct",
        "liabilities_to_assets_pct",
    ):
        table[column] = table[column].map(format_percentage)
    table["cash_to_liabilities_ratio"] = table["cash_to_liabilities_ratio"].map(
        lambda value: "Unavailable" if pd.isna(value) else f"{value:.4f}"
    )
    table["period_end"] = table["period_end"].dt.date
    _render_table(
        table.rename(
            columns={
                "period_end": "Period end",
                "fiscal_year": "SEC FY",
                "fiscal_quarter": "SEC quarter",
                "free_cash_flow": "Free cash flow",
                "free_cash_flow_margin_pct": "FCF margin",
                "r_and_d_intensity_pct": "R&D / revenue",
                "capex_intensity_pct": "CapEx / revenue",
                "liabilities_to_assets_pct": "Liabilities / assets",
                "cash_to_liabilities_ratio": "Cash / liabilities",
            }
        ),
        max_height="22rem",
    )
    st.caption(
        "Ratios come from the financial_ratios SQL view and are re-verified in the P5 audit by an independent "
        "Decimal recomputation. A ratio is unavailable when an input is missing or the denominator is zero."
    )


def _show_ai_era(data: Mapping[str, object], all_companies: list[str], minimum: date, maximum: date) -> None:
    _page_header(
        "AI-Era Financial Analysis",
        "Descriptive analysis of financial trajectories during the post-2023 period.",
        "P6 · descriptive only",
    )
    filter_companies, filter_period = st.columns([7, 5])
    with filter_companies:
        companies = st.multiselect("Selected companies", all_companies, default=all_companies[:4], key="ai_companies")
    with filter_period:
        start, end = _page_date_range("ai_era", minimum, maximum)
    if not companies:
        st.info("Choose at least one company to view its financial trajectory.")
        return

    with _panel("Descriptive analysis", "Interpretation notice"):
        st.warning(
            "This analysis identifies observed financial changes during the period. It does not establish that AI adoption caused those changes."
        )
        st.write(
            "Available: revenue, margin, QoQ/YoY and cross-company summaries. Not available: verified AI adoption measures, matched controls, causal inference, or macro/acquisition/product-mix controls."
        )

    summary = _table(data, "ai_summary")
    revenue_summary = summary.loc[summary["metric_code"].eq("REVENUE")].iloc[0]
    summary_cards = [
        (
            "Revenue endpoint median",
            format_percentage(revenue_summary["median_company_beginning_to_end_change_pct"]),
            "One beginning-to-end change per company",
        ),
        (
            "Row-pooled QoQ median",
            format_percentage(revenue_summary["median_qoq_change_pct"]),
            "Available company-period rows",
        ),
        (
            "Row-pooled YoY median",
            format_percentage(revenue_summary["median_yoy_change_pct"]),
            "Available company-period rows",
        ),
        ("Companies observed", str(revenue_summary["companies_with_observations"]), "Revenue coverage in P6 window"),
    ]
    columns = st.columns([3, 3, 3, 3], gap="small")
    for column, (label, value, context) in zip(columns, summary_cards):
        column.metric(label, value, help=context)

    metric_label = st.selectbox("Trajectory measure", list(AI_METRICS))
    column, _metric_code, metric_type = AI_METRICS[metric_label]
    trajectories = _company_rows(data, "ai_trajectories", companies, start, end)
    trajectories = trajectories.sort_values(["cik", "period_end"], kind="mergesort")
    main_chart, summary_chart = st.columns([8, 4], gap="medium")
    with main_chart:
        _chart_panel(
            trajectories,
            column,
            f"{metric_label} trajectory",
            "Financial trajectory during the post-2023 AI expansion period; dates use actual period_end.",
            percent=metric_type == "MARGIN",
        )
    with summary_chart:
        with _panel("Cross-company descriptive medians", "Not a ranking or exposure-group comparison."):
            st.caption(
                "QoQ/YoY medians pool comparison rows equally; endpoint medians use one observation per company."
            )
            summary_view = summary.copy()
            summary_view["Metric"] = summary_view["metric_code"].map(_metric_name)
            summary_view["Coverage"] = summary_view["coverage_pct"].map(lambda value: f"{value:.1f}%")
            summary_view["Endpoint median"] = summary_view.apply(
                lambda row: (
                    format_percentage(
                        row["median_company_beginning_to_end_change_pp"]
                        if row["metric_type"] == "MARGIN"
                        else row["median_company_beginning_to_end_change_pct"]
                    )
                    + (" pp" if row["metric_type"] == "MARGIN" else "")
                ),
                axis=1,
            )
            _render_table(summary_view[["Metric", "Coverage", "Endpoint median"]], max_height="21rem")

    growth = _company_rows(data, "ai_growth", companies, start, end)
    growth = growth.loc[growth["metric_code"].eq(_metric_code)]
    growth["company_label"] = growth["company"]
    qoq_column = "qoq_change_pp" if metric_type == "MARGIN" else "qoq_change_pct"
    yoy_column = "yoy_change_pp" if metric_type == "MARGIN" else "yoy_change_pct"
    qoq_col, yoy_col = st.columns([6, 6], gap="medium")
    with qoq_col:
        _chart_panel(
            growth,
            qoq_column,
            "Quarter-over-quarter changes",
            f"{metric_label} · available P6 comparisons.",
            percent=metric_type == "FLOW",
            percentage_points=metric_type == "MARGIN",
            color_column="company_label",
        )
    with yoy_col:
        _chart_panel(
            growth,
            yoy_column,
            "Year-over-year changes",
            f"{metric_label} · available P6 comparisons.",
            percent=metric_type == "FLOW",
            percentage_points=metric_type == "MARGIN",
            color_column="company_label",
        )

    with _panel("How to interpret", "Descriptive only"):
        st.write(
            "No AI exposure taxonomy or matched control group exists. The analysis does not control for macroeconomic conditions, acquisitions, prices, product mix, or accounting changes and does not estimate a counterfactual. OCF/CapEx and R&D coverage is incomplete; reporting dates are not perfectly aligned."
        )


def _show_data_explorer(data: Mapping[str, object], minimum: date, maximum: date) -> None:
    _page_header(
        "Data Explorer",
        "Inspect the SEC financial facts behind FinSight’s analytical views.",
        "Source records",
    )
    observations = _table(data, "observations")
    companies = sorted(observations["company"].dropna().unique())
    filters = st.columns([3, 3, 2, 4], gap="small")
    with filters[0]:
        company_filter = st.selectbox("Company", ["All companies", *companies], key="explorer_company")
    metric_codes = sorted(observations["metric_code"].dropna().unique())
    with filters[1]:
        metric_filter = st.selectbox(
            "Metric",
            ["All metrics", *metric_codes],
            key="explorer_metric",
            format_func=lambda code: "All metrics" if code == "All metrics" else _metric_name(code),
        )
    with filters[2]:
        availability = st.segmented_control(
            "Availability",
            ["Reported", "Missing"],
            default="Reported",
            key="explorer_availability",
        )
    with filters[3]:
        start, end = _page_date_range("data_explorer", minimum, maximum)
    if availability == "Reported":
        frame = filter_periods(observations, start=start, end=end)
        if company_filter != "All companies":
            frame = frame.loc[frame["company"].eq(company_filter)]
        if metric_filter != "All metrics":
            frame = frame.loc[frame["metric_code"].eq(metric_filter)]
        frame = frame.sort_values(["company", "period_end", "metric_code"], kind="mergesort")
        st.caption(
            f"{len(frame):,} reported observations match these filters. Values retain source units and filing provenance."
        )
    else:
        frame = _table(data, "company_metric_coverage").copy()
        if company_filter != "All companies":
            frame = frame.loc[frame["company"].eq(company_filter)]
        if metric_filter != "All metrics":
            frame = frame.loc[frame["metric_code"].eq(metric_filter)]
        frame = frame.loc[frame["missing_periods"].gt(0)]
        st.caption(
            "Missing-period counts summarize the full P5 source window; individual blank facts are not written as fabricated observation rows."
        )

    summary_columns = st.columns([3, 3, 3, 3], gap="small")
    for column, label, value in zip(
        summary_columns,
        ["Rows in view", "Companies in view", "Metrics in view", "Period scope"],
        [
            f"{len(frame):,}",
            f"{frame['company'].nunique():,}",
            f"{frame['metric_code'].nunique():,}",
            f"{start:%Y-%m} – {end:%Y-%m}" if availability == "Reported" else "Full P5 source window",
        ],
    ):
        with column:
            with st.container(border=True):
                st.metric(label, value)

    size = 25
    page_count = max(1, (len(frame) + size - 1) // size)
    page_number = st.number_input("Table page", min_value=1, max_value=page_count, value=1, step=1)
    page = frame.iloc[(page_number - 1) * size : page_number * size].copy()
    panel_title = "Observed source records" if availability == "Reported" else "Missing source coverage"
    panel_detail = (
        "Filtered actual SEC XBRL facts with filing provenance."
        if availability == "Reported"
        else "P5 aggregate counts of company-periods without an available fact."
    )
    with _panel(panel_title, panel_detail):
        if page.empty:
            st.info("No rows match the selected company and metric filters.")
        elif availability == "Missing":
            page["metric_code"] = page["metric_code"].map(_metric_name)
            page = page.rename(
                columns={
                    "company": "Company",
                    "cik": "CIK",
                    "metric_code": "Metric",
                    "expected_periods": "Expected periods",
                    "observed_periods": "Observed periods",
                    "missing_periods": "Missing periods",
                    "coverage_pct": "Coverage (%)",
                }
            )
            page["Coverage (%)"] = page["Coverage (%)"].map(lambda value: f"{value:.2f}%")
            _render_table(
                page[
                    [
                        "Company",
                        "CIK",
                        "Metric",
                        "Expected periods",
                        "Observed periods",
                        "Missing periods",
                        "Coverage (%)",
                    ]
                ],
                max_height="34rem",
            )
        else:
            page["metric_code"] = page["metric_code"].map(_metric_name)
            page["period_end"] = page["period_end"].dt.strftime("%Y-%m-%d")
            page["value"] = page["value"].map(format_financial)
            page = page.rename(
                columns={
                    "company": "Company",
                    "cik": "CIK",
                    "fiscal_year": "SEC FY",
                    "fiscal_quarter": "SEC quarter",
                    "period_end": "Actual period end",
                    "metric_code": "Metric",
                    "value": "Reported value",
                    "unit": "Unit",
                    "source_tag": "SEC tag",
                    "source_adsh": "Accession",
                    "calculation_method": "Fact method",
                }
            )
            visible = [
                "Company",
                "CIK",
                "SEC FY",
                "SEC quarter",
                "Actual period end",
                "Metric",
                "Reported value",
                "Unit",
                "SEC tag",
                "Accession",
                "Fact method",
            ]
            _render_table(page[visible], max_height="34rem")

    with st.expander("About this dataset"):
        st.markdown(
            "**Source**  Public SEC XBRL quarterly datasets, 2023 Q1–2026 Q2.\n\n**Coverage**  Twelve public companies; source availability varies by metric and period.\n\n**Provenance**  Observed facts retain SEC tag, accession, taxonomy version, unit, and calculation method."
        )
        roster = _table(data, "period_kpis")[["company", "cik"]].drop_duplicates().sort_values("company")
        _render_table(roster.rename(columns={"company": "Company", "cik": "CIK"}), max_height="18rem")
        metric_descriptions = [
            ("Revenue", "Reported revenue flow."),
            ("Operating income", "Income from operations."),
            ("Net income", "Reported net earnings or loss."),
            ("Operating margin", "P3-computed operating income divided by revenue."),
            ("Net margin", "P3-computed net income divided by revenue."),
            ("Operating cash flow", "Reported cash flow from operating activities."),
            ("Capital expenditure", "Reported property, plant, equipment, or productive-asset spending."),
            ("Research and development", "Mapped R&D expense when available."),
            ("Cash / assets / liabilities", "Instant balance-sheet values at reported period end."),
        ]
        _render_table(pd.DataFrame(metric_descriptions, columns=["Standardized metric", "Definition"]))


def _show_methodology(data: Mapping[str, object]) -> None:
    coverage = coverage_summary(dict(data))
    _page_header(
        "Methodology",
        "From public SEC filing facts to validated company-period analytics.",
        "Architecture and evidence",
    )
    st.write(
        "FinSight keeps source extraction, normalization, database analytics, validation, and presentation as distinct stages. Each layer consumes the preceding layer’s artifacts; the dashboard does not recalculate P2–P6 measures."
    )

    stages = [
        (
            "SEC",
            "Data ingestion",
            "Quarterly SEC XBRL datasets provide submissions, numeric facts, taxonomy tags, and presentation relationships.",
            f"Period ends covered: {coverage['first_period_end']} to {coverage['last_period_end']}",
        ),
        (
            "P2",
            "XBRL normalization",
            "Selected facts are mapped into standardized company, period, metric, unit, and provenance records.",
            f"COMPLETE · {coverage['companies']} companies · {coverage['facts']:,} financial facts",
        ),
        (
            "DB",
            "PostgreSQL storage",
            "Relational tables and constraints store normalized facts and source relationships.",
            f"COMPLETE · {coverage['periods']} periods",
        ),
        (
            "P3",
            "SQL analytics",
            "Views supply margins, growth, variances, annual trends, and comparison inputs.",
            "COMPLETE · analytical views validated",
        ),
        (
            "P4",
            "Python KPI analytics",
            "Pandas exports SQL results and actual observations to reproducible CSV artifacts.",
            "COMPLETE · 10 outputs validated",
        ),
        (
            "P5",
            "Data quality validation",
            "Source reconciliation, chronology, fact keys, units, coverage, and P4/P3 agreement are checked.",
            f"{coverage['p5_status']} · {coverage['p5_counts']}",
        ),
        (
            "P6",
            "AI-era descriptive analysis",
            "Existing P4 actuals are compared by actual dates; summary medians preserve documented row and endpoint weighting.",
            "COMPLETE · descriptive only; no causal inference",
        ),
        (
            "P7",
            "Dashboard",
            "Streamlit presents existing verified analytics and quality reports for interactive exploration.",
            "COMPLETE · read-only presentation layer",
        ),
    ]
    st.subheader("Pipeline architecture")
    for index, (code, name, purpose, evidence) in enumerate(stages):
        with st.container(border=True):
            stage_code, stage_body, stage_status = st.columns([1, 8, 3], gap="small")
            with stage_code:
                st.markdown(f'<p class="finsight-kicker">{escape(code)}</p>', unsafe_allow_html=True)
            with stage_body:
                st.markdown(f'<p class="fs-panel-title">{escape(name)}</p>', unsafe_allow_html=True)
                st.markdown(f'<p class="fs-panel-detail">{escape(purpose)}</p>', unsafe_allow_html=True)
            with stage_status:
                st.caption(evidence)
        if index < len(stages) - 1:
            st.markdown('<p class="fs-flow-arrow">↓</p>', unsafe_allow_html=True)

    st.subheader("Analytical handling")
    handling = [
        (
            "Source facts",
            "Direct reported facts and guarded YTD-difference derivations retain tags, accessions, units, and calculation methods.",
        ),
        (
            "Chronology",
            "Actual period_end determines ordering. SEC fiscal-year and quarter labels remain reported identifiers, including NVIDIA’s January year-end.",
        ),
        (
            "Missing observations",
            "Nulls and sparse metrics remain visible. The pipeline does not interpolate, zero-fill, annualize partial flows, or synthesize Q4 flows.",
        ),
        (
            "Growth",
            "P3/P4 comparison values are used as supplied. Percentage change uses the absolute prior-value magnitude; loss-period changes are directional, not conventional positive-base growth.",
        ),
        (
            "AI-era summaries",
            "QoQ/YoY medians pool available company-period comparison rows. Endpoint medians use one beginning-to-end observation per company, with flow endpoint changes rounded to four decimals before aggregation.",
        ),
    ]
    for offset in (0, 3):
        columns = st.columns(3, gap="medium")
        for column, (topic, explanation) in zip(columns, handling[offset : offset + 3]):
            with column:
                with _panel(topic, "Data handling principle"):
                    st.write(explanation)
    with st.expander("Project documentation"):
        st.write(
            "Detailed source documentation is maintained in the project docs directory: data dictionary, financial concept mapping, quarterly-data method, P5 validation, and P6 analysis and limitations."
        )


def _show_about(data: Mapping[str, object]) -> None:
    coverage = coverage_summary(dict(data))
    _page_header(
        "About FinSight",
        "A public-data analytics project built to make financial reporting easier to inspect and explain.",
        "Project overview",
    )
    about, purpose = st.columns([6, 6], gap="medium")
    with about:
        with _panel("What is FinSight?", "Project overview"):
            st.write(
                "FinSight turns public-company SEC XBRL filings into normalized financial records, validated SQL/Python outputs, and an interactive research interface."
            )
    with purpose:
        with _panel("Why it was built", "The problem it addresses"):
            st.write(
                "Public filings are difficult to compare consistently. FinSight demonstrates an auditable path to company-period metrics while keeping provenance, nulls, and limitations visible."
            )

    st.subheader("Milestone record")
    milestones = [
        ("P2", "SEC normalization and relational foundation", "COMPLETE"),
        ("P3", "SQL analytical views", "COMPLETE"),
        ("P4", "Python KPI analytics", "COMPLETE"),
        ("P5", "Data-quality validation", f"COMPLETE · {coverage['p5_status']}"),
        ("P6", "AI-era descriptive analysis", "COMPLETE · NON-CAUSAL"),
        ("P7", "Interactive dashboard and product UX", "COMPLETE"),
    ]
    _render_table(pd.DataFrame(milestones, columns=["Milestone", "Deliverable", "Status"]))

    technology, limitations = st.columns([5, 7], gap="medium")
    with technology:
        with _panel("Technology", "Implemented stack"):
            st.write("Python · Pandas · NumPy · PostgreSQL · SQL · Streamlit · Plotly · SEC XBRL")
            st.caption("P2–P7 pipeline status: complete and documented.")
    with limitations:
        with _panel("Limitations", "Interpret results within scope"):
            st.markdown(
                f"- {coverage['companies']}-company sample; not representative or AI-exposure matched.\n- Source coverage varies; missing facts are not imputed.\n- No AI adoption measure or causal identification.\n- No budget or synthetic operational dataset is included."
            )
    with _panel("Possible future extensions", "Not implemented in this release"):
        st.write(
            "Richer forecasting, anomaly detection, scenario analysis, broader company coverage, and additional verified data sources remain potential future work."
        )


@st.cache_data(show_spinner=False)
def _load_provenance_facts() -> pd.DataFrame | None:
    return load_provenance_facts(PROCESSED_DIR)


def _show_provenance() -> None:
    _page_header(
        "Fact Provenance",
        "Every number traces back to specific SEC filings and a stated calculation.",
        "Source lineage",
    )
    facts = _load_provenance_facts()
    if facts is None:
        st.info(f"The P2 artifact financial_facts.csv was not found in {PROCESSED_DIR}; run the build stage first.")
        return
    left, middle, right = st.columns(3)
    with left:
        company = st.selectbox("Company", sorted(facts["company"].unique()), key="prov_company")
    selected = facts.loc[facts["company"].eq(company)]
    with middle:
        metric = st.selectbox(
            "Metric", sorted(selected["metric"].unique()), format_func=_metric_name, key="prov_metric"
        )
    selected = selected.loc[selected["metric"].eq(metric)].sort_values("period_end")
    with right:
        by_label = {
            f"FY{row.fiscal_year} {row.fiscal_quarter} ({row.period_end:%Y-%m-%d})": index
            for index, row in selected.iterrows()
        }
        options = list(by_label)
        chosen = st.selectbox("Period", options, index=len(options) - 1, key="prov_period")
    fact = selected.loc[by_label[chosen]]

    value, method, source = st.columns(3)
    value.metric(
        "Reported value", format_financial(float(fact["value"])), help=f"Exact: {fact['value']} {fact['unit']}"
    )
    method.metric("Calculation", fact["calculation_method"].replace("_", " "))
    source.metric("XBRL concept", fact["source_tag"], help=f"Taxonomy {fact['taxonomy_version']}")
    st.markdown(
        f"**How this value was produced:** {DERIVATIONS.get(fact['calculation_method'], fact['calculation_method'])}"
    )

    rows = [
        (
            "Current filing" if fact["calculation_method"] == "ytd_difference" else "Filing",
            fact["source_adsh"].split("|")[0],
            fact["source_ddate"],
            fact["source_qtrs"],
            fact["source_value"],
        ),
    ]
    if fact["calculation_method"] == "ytd_difference":
        rows.append(
            (
                "Prior YTD filing",
                fact["prior_source_adsh"],
                fact["prior_source_ddate"],
                fact["prior_source_qtrs"].split(".")[0],
                fact["prior_source_value"],
            )
        )
        recomputed = Decimal(fact["source_value"]) - Decimal(fact["prior_source_value"])
        if recomputed == Decimal(fact["value"]):
            st.success(
                f"Recomputed {fact['source_value']} - {fact['prior_source_value']} = {recomputed}: matches the stored value."
            )
        else:
            st.error(f"Recomputed difference {recomputed} does not match the stored value {fact['value']}.")
    table = pd.DataFrame(rows, columns=["Role", "Accession", "Period end (ddate)", "SEC qtrs", "Value"])
    st.dataframe(table, hide_index=True, width="stretch")
    for role, accession, *_ in rows:
        try:
            st.markdown(f"- {role}: [{accession} on SEC EDGAR]({edgar_filing_index_url(fact['cik'], accession)})")
        except InvalidRequestError:
            st.markdown(f"- {role}: {accession}")
    st.caption(
        "Values come from the SEC Financial Statement Data Sets (num.txt) for the consolidated entity "
        "(no segments, no co-registrant). Links open the filing index on SEC EDGAR."
    )


def _show_data_quality(data: Mapping[str, object], companies: list[str]) -> None:
    _page_header(
        "Data Quality",
        "FinSight validates normalized financial data before exposing it through analytics.",
        "P5 validation",
    )
    summary = cast(dict[str, object], data["p5_summary"])
    counts = cast(dict[str, int], summary["counts"])
    st.caption(f"P5 audit status: {summary['overall_status']} | Generated {summary['generated_at']}")
    columns = st.columns(4)
    for column, (label, key) in zip(
        columns,
        [
            ("PASS", "PASS"),
            ("Expected sparsity", "EXPECTED SPARSITY"),
            ("Warnings", "WARNING"),
            ("Failures", "FAILURE"),
        ],
    ):
        column.metric(label, counts[key])
    definitions, chronology = st.columns([8, 4], gap="medium")
    with definitions:
        with _panel("Validation outcome", "How to interpret the P5 status"):
            st.markdown(
                "**PASS** means checks completed successfully. **Expected sparsity** reflects source coverage limits. **Warnings** and **failures** are unresolved findings"
                + (
                    "; this report has none."
                    if counts["WARNING"] + counts["FAILURE"] == 0
                    else "; see the findings table below."
                )
            )
            st.caption(
                "Expected sparsity means an SEC fact or comparison baseline is unavailable. Null values are not treated as zero or imputed."
            )
    with chronology:
        with _panel("NVIDIA chronology", "Validator correction"):
            st.write(
                "SEC labels were preserved. Chronology now uses actual period_end dates instead of fiscal-year arithmetic; the source dataset was not corrupted."
            )

    findings = _table(data, "p5_findings").copy()

    def _quality_topic(check: str) -> str:
        lowered = check.lower()
        if "source" in lowered or "raw_num" in lowered or "accession" in lowered:
            return "Source reconciliation"
        if "duplicate" in lowered or "natural_key" in lowered or "uniqueness" in lowered:
            return "Duplicate detection"
        if "period" in lowered or "quarter" in lowered:
            return "Period validation"
        if "unit" in lowered:
            return "Unit validation"
        if "q4" in lowered or "annual_flow" in lowered:
            return "Q4 flow handling"
        if lowered.startswith("p3_") or lowered.startswith("p4_output_"):
            return "P3/P4 consistency"
        return "Financial fact validation"

    findings["topic"] = findings["check"].map(_quality_topic)
    topic_counts = findings.groupby(["topic", "category"]).size().unstack(fill_value=0).reset_index()
    for count_name in ("PASS", "EXPECTED SPARSITY", "WARNING", "FAILURE"):
        if count_name not in topic_counts.columns:
            topic_counts[count_name] = 0
    topic_counts = topic_counts[["topic", "PASS", "EXPECTED SPARSITY", "WARNING", "FAILURE"]]
    checks_col, checks_context = st.columns([8, 4], gap="medium")
    with checks_col:
        with _panel("Validation checks", "P5 checks grouped by what they verify."):
            _render_table(
                topic_counts.rename(
                    columns={
                        "topic": "Validation category",
                        "PASS": "Pass",
                        "EXPECTED SPARSITY": "Expected sparsity",
                        "WARNING": "Warnings",
                        "FAILURE": "Failures",
                    }
                )
            )
    with checks_context:
        with _panel("Quality principles", "Source-to-output controls"):
            st.markdown(
                "Source reconciliation\n\nActual-date period validation\n\nDuplicate-key detection\n\nUnit/sign checks\n\nQ4 flow preservation\n\nP3/P4 consistency"
            )

    filter_companies, filter_metrics = st.columns([6, 6], gap="medium")
    with filter_companies:
        companies = st.multiselect(
            "Companies for coverage view", companies, default=companies[:4], key="quality_companies"
        )
    coverage = _table(data, "company_metric_coverage")
    coverage = coverage.loc[coverage["company"].isin(companies)]
    metrics = sorted(coverage["metric_code"].dropna().unique())
    default_metrics = [metric for metric in ("REVENUE", "OPERATING_CASH_FLOW", "CAPEX", "R_AND_D") if metric in metrics]
    with filter_metrics:
        selected_metrics = st.multiselect(
            "Coverage metrics",
            metrics,
            default=default_metrics,
            format_func=_metric_name,
        )
    coverage = coverage.loc[coverage["metric_code"].isin(selected_metrics)].copy()
    coverage["metric_label"] = coverage["metric_code"].map(_metric_name)
    if coverage.empty:
        st.info("No coverage rows match the selected companies and metrics.")
    else:
        figure = px.bar(
            coverage,
            x="company",
            y="coverage_pct",
            color="metric_label",
            barmode="group",
            labels={"company": "Company", "coverage_pct": "Observed periods (%)", "metric_label": "Metric"},
            color_discrete_sequence=THEMES["dark" if st.session_state["dark_mode"] else "light"]["palette"],
        )
        theme = THEMES["dark" if st.session_state["dark_mode"] else "light"]
        figure.update_layout(
            template={"layout": {"font": {"color": theme["text"]}, "yaxis": {"gridcolor": theme["grid"]}}},
            paper_bgcolor=theme["surface"],
            plot_bgcolor=theme["surface"],
            height=420,
            margin={"l": 10, "r": 10, "t": 20, "b": 10},
            yaxis={"range": [0, 100], "gridcolor": theme["grid"]},
            showlegend=True,
        )
        with _panel("Company-level coverage", "Observed source periods as a share of expected periods."):
            st.plotly_chart(figure, width="stretch", theme=None, config={"displayModeBar": False, "responsive": True})
            coverage_display = coverage.rename(
                columns={
                    "company": "Company",
                    "cik": "CIK",
                    "metric_label": "Metric",
                    "expected_periods": "Expected periods",
                    "observed_periods": "Observed periods",
                    "missing_periods": "Missing periods",
                    "coverage_pct": "Coverage (%)",
                }
            ).copy()
            coverage_display["Coverage (%)"] = coverage_display["Coverage (%)"].map(lambda value: f"{value:.2f}%")
            _render_table(coverage_display)

    quarter_coverage = _table(data, "quarter_metric_coverage")
    quarter_coverage = quarter_coverage.loc[quarter_coverage["metric_code"].isin(selected_metrics)]
    quarter_coverage = quarter_coverage.rename(
        columns={
            "fiscal_quarter": "SEC quarter",
            "metric_code": "Metric",
            "expected_periods": "Expected periods",
            "observed_periods": "Observed periods",
            "missing_periods": "Missing periods",
            "coverage_pct": "Coverage (%)",
        }
    ).copy()
    quarter_coverage["Metric"] = quarter_coverage["Metric"].map(_metric_name)
    quarter_coverage["Coverage (%)"] = quarter_coverage["Coverage (%)"].map(lambda value: f"{value:.2f}%")
    with _panel("Quarter-level coverage", "Source availability by reported SEC quarter."):
        _render_table(quarter_coverage)
    with st.expander("Detailed P5 validation findings"):
        detail = findings[["category", "check", "expected", "observed"]].copy()
        detail["check"] = detail["check"].str.replace("_", " ").str.capitalize()
        _render_table(
            detail.rename(
                columns={
                    "category": "Result",
                    "check": "Validation check",
                    "expected": "Expected",
                    "observed": "Observed",
                }
            )
        )


try:
    dashboard_data = _load_data()
except DashboardDataError as error:
    st.error(str(error))
    st.stop()

period_kpis = _table(dashboard_data, "period_kpis")
companies = sorted(period_kpis["company"].dropna().unique())
period_dates = pd.concat(
    [
        _table(dashboard_data, key)["period_end"]
        for key in (
            "period_kpis",
            "observations",
            "growth",
            "variance",
            "cash_flow",
            "cash_position",
            "ai_trajectories",
            "ai_growth",
            "ai_profitability",
        )
    ],
    ignore_index=True,
).dropna()
minimum_period = period_dates.min().date()
maximum_period = period_dates.max().date()

st.sidebar.markdown('<p class="finsight-kicker">FIN|SIGHT</p>', unsafe_allow_html=True)
st.sidebar.caption("Financial intelligence")
st.session_state.setdefault("page", "Home")
for group, pages in NAVIGATION.items():
    st.sidebar.markdown(f'<p class="finsight-kicker">{escape(group)}</p>', unsafe_allow_html=True)
    for page in pages:
        key = page.lower().replace(" ", "_").replace("&", "and").replace("-", "_")
        st.sidebar.button(
            page,
            key=f"nav_{key}",
            type="primary" if st.session_state["page"] == page else "secondary",
            width="stretch",
            on_click=_navigate,
            args=(page,),
        )

with st.sidebar.container(border=True):
    st.markdown("**Data coverage**")
    _sidebar_coverage = coverage_summary(dict(dashboard_data))
    st.markdown(
        f"{_sidebar_coverage['companies']} public companies\n\n"
        f"{_sidebar_coverage['first_period_end']:%Y}–{_sidebar_coverage['last_period_end']:%Y} · SEC XBRL"
    )

page = st.session_state["page"]
_topbar(page)
active_theme = THEMES["dark" if st.session_state["dark_mode"] else "light"]
_apply_theme(active_theme)

if page == "Home":
    _show_home(dashboard_data)
elif page == "Company Analysis":
    _show_company_analysis(dashboard_data, minimum_period, maximum_period)
elif page == "Financial Performance":
    _show_financial_performance(dashboard_data, minimum_period, maximum_period)
elif page == "Cash Flow":
    _show_cash_flow(dashboard_data, minimum_period, maximum_period)
elif page == "AI-Era Analysis":
    _show_ai_era(dashboard_data, companies, minimum_period, maximum_period)
elif page == "Data Explorer":
    _show_data_explorer(dashboard_data, minimum_period, maximum_period)
elif page == "Fact Provenance":
    _show_provenance()
elif page == "Data Quality":
    _show_data_quality(dashboard_data, companies)
elif page == "Methodology":
    _show_methodology(dashboard_data)
else:
    _show_about(dashboard_data)
