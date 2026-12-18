"""Add the financial_ratios view (free cash flow, intensities, leverage, cash coverage).

The other analytics views are re-applied unchanged (CREATE OR REPLACE with identical definitions);
the only new object is ``financial_ratios``. Downgrade drops it.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18
"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op

from finsight.database import split_sql_statements

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def upgrade() -> None:
    for statement in split_sql_statements((SQL_DIR / "0003_analytics_views.sql").read_text(encoding="utf-8")):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS financial_ratios")
