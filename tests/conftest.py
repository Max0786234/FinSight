"""Shared fixtures and environment-aware test selection.

Test tiers
----------
* Hermetic (default): run anywhere, using the synthetic SEC fixtures in ``sec_fixtures.py``.
* ``@pytest.mark.sec_data``: need the real SEC quarter folders  -> set FINSIGHT_SEC_ROOT.
* ``@pytest.mark.artifacts``: need generated data/ artifacts   -> set FINSIGHT_ARTIFACTS_ROOT.
* ``@pytest.mark.postgres``: need a disposable PostgreSQL DB    -> set FINSIGHT_TEST_DATABASE_URL.

Missing prerequisites skip the test with an explicit reason instead of failing it.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url

from finsight.settings import get_settings
from finsight.standardization.dataset import build_financial_dataset
from tests.sec_fixtures import SYNTHETIC_COMPANIES, write_synthetic_sec_root

ROOT = Path(__file__).resolve().parents[1]
SEC_ROOT = Path(os.getenv("FINSIGHT_SEC_ROOT", ROOT)).expanduser().resolve()
ARTIFACTS_ROOT = Path(os.getenv("FINSIGHT_ARTIFACTS_ROOT", ROOT / "data")).expanduser().resolve()
TEST_DATABASE_URL = os.getenv("FINSIGHT_TEST_DATABASE_URL")


def _has_sec_data() -> bool:
    return (SEC_ROOT / "2023q1" / "sub.txt").is_file()


def _has_artifacts() -> bool:
    return (ARTIFACTS_ROOT / "analytics" / "company_period_kpis.csv").is_file() and (
        ARTIFACTS_ROOT / "quality" / "p5_summary.json"
    ).is_file()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    unavailable = {
        "sec_data": (not _has_sec_data(), f"real SEC folders not found under {SEC_ROOT} (set FINSIGHT_SEC_ROOT)"),
        "artifacts": (
            not _has_artifacts(),
            f"generated artifacts not found under {ARTIFACTS_ROOT} (set FINSIGHT_ARTIFACTS_ROOT)",
        ),
        "postgres": (not TEST_DATABASE_URL, "FINSIGHT_TEST_DATABASE_URL is not set"),
    }
    for item in items:
        for marker, (missing, reason) in unavailable.items():
            if missing and marker in item.keywords:
                item.add_marker(pytest.mark.skip(reason=reason))


# ----------------------------------------------------------------------------- real data
@pytest.fixture(scope="session")
def sec_root() -> Path:
    return SEC_ROOT


@pytest.fixture(scope="session")
def artifacts_root() -> Path:
    return ARTIFACTS_ROOT


@pytest.fixture(scope="session")
def financial_dataset():
    """The real normalized dataset (≈2 minutes on the full SEC download)."""
    if not _has_sec_data():
        pytest.skip(f"real SEC folders not found under {SEC_ROOT}")
    return build_financial_dataset(SEC_ROOT)


# ----------------------------------------------------------------------------- synthetic data
@pytest.fixture(scope="session")
def synthetic_sec_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_synthetic_sec_root(tmp_path_factory.mktemp("sec"))


@pytest.fixture(scope="session")
def synthetic_dataset(synthetic_sec_root: Path):
    return build_financial_dataset(synthetic_sec_root, SYNTHETIC_COMPANIES)


# ----------------------------------------------------------------------------- PostgreSQL
@pytest.fixture
def pg_engine():
    """A fresh, empty ``public`` schema in a disposable test database.

    Safety guard: refuses any database whose name does not contain ``test``, so a mistyped URL
    can never wipe a real FinSight database.
    """
    if not TEST_DATABASE_URL:
        pytest.skip("FINSIGHT_TEST_DATABASE_URL is not set")
    url = make_url(TEST_DATABASE_URL)
    if "test" not in (url.database or "").lower():
        pytest.fail(f"Refusing to reset non-test database {url.database!r}; its name must contain 'test'")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
        connection.exec_driver_sql("CREATE SCHEMA public")
    yield engine
    engine.dispose()


# ----------------------------------------------------------------------------- settings isolation
@pytest.fixture
def isolated_settings(monkeypatch: pytest.MonkeyPatch):
    """Clear cached settings before and after a test that changes FINSIGHT_* variables."""
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()
