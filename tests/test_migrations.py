"""Alembic migrations: no drift from the code's schema, and a safe path for existing databases."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from finsight.database import METADATA, create_schema, load_financial_data, split_sql_statements
from finsight.p3_sql import ANALYTICS_VIEWS
from tests.conftest import ROOT, TEST_DATABASE_URL

MIGRATION_SQL = ROOT / "migrations" / "sql"


def _config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["database_url"] = TEST_DATABASE_URL
    config.attributes["configure_logger"] = False
    return config


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def test_single_linear_history():
    script = ScriptDirectory.from_config(_config())
    assert script.get_heads() == ["0003"]
    assert [rev.revision for rev in script.walk_revisions()] == ["0003", "0002", "0001"]


def test_head_migration_view_sql_equals_the_live_sql_files():
    # The pipeline applies sql/*.sql directly; the head migration must create exactly the same views.
    assert _text(MIGRATION_SQL / "0003_analytics_views.sql") == _text(ROOT / "sql" / "analytics_views.sql")
    assert _text(MIGRATION_SQL / "0001_core_views.sql") == _text(ROOT / "sql" / "views.sql")


def _view_columns(engine):
    query = text(
        """SELECT c.relname, a.attnum, a.attname, format_type(a.atttypid, a.atttypmod)
           FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
           WHERE c.relkind = 'v' AND c.relnamespace = 'public'::regnamespace AND a.attnum > 0
           ORDER BY 1, 2"""
    )
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(query)]


def _schema_diff(engine):
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        return compare_metadata(context, METADATA)


@pytest.mark.postgres
def test_upgrade_from_empty_matches_metadata_and_creates_every_view(pg_engine):
    command.upgrade(_config(), "head")
    assert _schema_diff(pg_engine) == []
    views = set(inspect(pg_engine).get_view_names())
    assert set(ANALYTICS_VIEWS) <= views
    assert "company_period_financial_metrics" in views


@pytest.mark.postgres
def test_downgrade_and_reupgrade_round_trip(pg_engine):
    command.upgrade(_config(), "head")
    head_columns = _view_columns(pg_engine)
    command.downgrade(_config(), "0002")
    assert "financial_ratios" not in inspect(pg_engine).get_view_names()
    command.downgrade(_config(), "0001")
    without_ratios = [column for column in head_columns if column[0] != "financial_ratios"]
    assert _view_columns(pg_engine) == without_ratios  # 0002 keeps every view column name and type
    command.upgrade(_config(), "head")
    command.downgrade(_config(), "base")
    assert inspect(pg_engine).get_table_names() == ["alembic_version"]


@pytest.mark.postgres
def test_existing_database_is_stamped_then_upgraded_in_place_without_touching_data(pg_engine, synthetic_dataset):
    # A database built before migrations existed: create_schema + the pre-migration analytics views.
    create_schema(pg_engine)
    load_financial_data(pg_engine, synthetic_dataset.facts, synthetic_dataset.companies)
    with pg_engine.begin() as connection:
        for statement in split_sql_statements(_text(MIGRATION_SQL / "0001_analytics_views.sql")):
            connection.exec_driver_sql(statement)
    assert _schema_diff(pg_engine) == []

    command.stamp(_config(), "0001")
    command.upgrade(_config(), "head")

    with pg_engine.connect() as connection:
        facts = connection.execute(text("SELECT COUNT(*) FROM financial_facts")).scalar_one()
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        definition = connection.execute(
            text("SELECT pg_get_viewdef('financial_time_series_inputs'::regclass)")
        ).scalar_one()
    assert facts == len(synthetic_dataset.facts)
    assert version == "0003"
    assert "LATERAL" in definition.upper()
