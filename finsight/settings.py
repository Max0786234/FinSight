"""Typed, environment-driven configuration for every FinSight stage.

All paths and connection details are resolved here once, so pipeline stages, the API and
the dashboard never hard-code ``ROOT / "data"``. Values come from environment variables
(optionally loaded from a local ``.env`` file); nothing secret is ever logged or written.

Environment variables
---------------------
FINSIGHT_SEC_ROOT        Folder containing the SEC quarter folders (``2023q1/`` ...). Default: project root.
FINSIGHT_DATA_DIR        Root for generated artifacts. Default: ``<project>/data``.
FINSIGHT_COMPANIES_FILE  TOML company universe. Default: ``<project>/config/companies.toml``.
FINSIGHT_DATABASE_URL    SQLAlchemy URL. If unset, built from DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD.
FINSIGHT_LOG_FORMAT      ``text`` (default) or ``json``.
FINSIGHT_LOG_LEVEL       Logging level name. Default: ``INFO``.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COMPANIES_FILE = PROJECT_ROOT / "config" / "companies.toml"


class ConfigurationError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


def load_company_universe(path: str | Path = DEFAULT_COMPANIES_FILE) -> dict[str, str]:
    """Return ``{cik: company_name}`` from a TOML universe file, validating every entry."""
    source = Path(path)
    if not source.is_file():
        raise ConfigurationError(f"Company universe file not found: {source}")
    with source.open("rb") as handle:
        document = tomllib.load(handle)
    companies: dict[str, str] = {}
    for entry in document.get("company", []):
        cik = str(entry.get("cik", "")).strip()
        name = str(entry.get("name", "")).strip()
        if not cik.isdigit() or int(cik) <= 0 or len(cik) > 10 or cik.startswith("0"):
            raise ConfigurationError(f"Invalid CIK {cik!r} in {source} (digits only, no leading zeros)")
        if not name:
            raise ConfigurationError(f"Company {cik} in {source} has no name")
        if cik in companies:
            raise ConfigurationError(f"Duplicate CIK {cik} in {source}")
        companies[cik] = name
    if not companies:
        raise ConfigurationError(f"No companies defined in {source}")
    return companies


@dataclass(frozen=True)
class Settings:
    project_root: Path
    sec_root: Path
    data_dir: Path
    companies_file: Path
    companies: Mapping[str, str] = field(repr=False)
    database_url: URL | str | None = field(default=None, repr=False)
    log_format: str = "text"
    log_level: str = "INFO"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def analytics_dir(self) -> Path:
        return self.data_dir / "analytics"

    @property
    def quality_dir(self) -> Path:
        return self.data_dir / "quality"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def require_database_url(self) -> URL | str:
        if self.database_url is None:
            raise ConfigurationError(
                "No database configured: set FINSIGHT_DATABASE_URL, or DB_PASSWORD (with DB_HOST/DB_PORT/"
                "DB_NAME/DB_USER) in the environment or the project .env file."
            )
        return self.database_url


def _database_url_from_env(env: Mapping[str, str]) -> URL | str | None:
    explicit = env.get("FINSIGHT_DATABASE_URL")
    if explicit:
        return explicit
    password = env.get("DB_PASSWORD")
    if not password:
        return None
    return URL.create(
        "postgresql+psycopg2",
        username=env.get("DB_USER", "postgres"),
        password=password,
        host=env.get("DB_HOST", "localhost"),
        port=int(env.get("DB_PORT", "5432")),
        database=env.get("DB_NAME", "finsight"),
    )


def load_settings(env: Mapping[str, str] | None = None, project_root: Path = PROJECT_ROOT) -> Settings:
    """Build settings from an explicit mapping (tests) or the process environment."""
    if env is None:
        load_dotenv(project_root / ".env")
        env = os.environ
    companies_file = _project_path(
        env.get("FINSIGHT_COMPANIES_FILE"), project_root, project_root / "config" / "companies.toml"
    )
    log_format = env.get("FINSIGHT_LOG_FORMAT", "text").lower()
    if log_format not in {"text", "json"}:
        raise ConfigurationError("FINSIGHT_LOG_FORMAT must be 'text' or 'json'")
    return Settings(
        project_root=project_root,
        sec_root=_project_path(env.get("FINSIGHT_SEC_ROOT"), project_root, project_root),
        data_dir=_project_path(env.get("FINSIGHT_DATA_DIR"), project_root, project_root / "data"),
        companies_file=companies_file,
        companies=load_company_universe(companies_file),
        database_url=_database_url_from_env(env),
        log_format=log_format,
        log_level=env.get("FINSIGHT_LOG_LEVEL", "INFO").upper(),
    )


def _project_path(value: str | None, project_root: Path, default: Path) -> Path:
    """Resolve a configured path; relative paths are relative to the project root, not the working directory."""
    path = Path(value).expanduser() if value else default
    return (path if path.is_absolute() else project_root / path).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, resolved once. Call ``get_settings.cache_clear()`` after changing env vars."""
    return load_settings()
