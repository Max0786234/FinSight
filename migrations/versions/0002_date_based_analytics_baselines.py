"""Date-based QoQ/YoY baselines in the variance and time-series views.

Replaces the analytics views with ``migrations/sql/0002_analytics_views.sql`` (identical to
``sql/analytics_views.sql`` at this revision). Column names, order and types are unchanged, so
``CREATE OR REPLACE VIEW`` applies in place and no data is touched. Downgrade restores the 0001 views.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18
"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op

from finsight.database import split_sql_statements

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def _run(name: str) -> None:
    for statement in split_sql_statements((SQL_DIR / name).read_text(encoding="utf-8")):
        op.execute(statement)


def upgrade() -> None:
    _run("0002_analytics_views.sql")


def downgrade() -> None:
    _run("0001_analytics_views.sql")
