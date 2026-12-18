"""Business rules for read access: input validation, provenance assembly and quality reporting.

The service layer is the only place that knows how a stored number is explained to a reader:
which SEC filings it came from, how it was derived, and where to open those filings on EDGAR.
It depends on a repository object, so it can be tested without HTTP and reused by other clients.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from finsight.repository import FinancialRepository

CIK_PATTERN = re.compile(r"^[0-9]{1,10}$")
EDGAR_ARCHIVE = "https://www.sec.gov/Archives/edgar/data"


class NotFoundError(LookupError):
    pass


class InvalidRequestError(ValueError):
    pass


def edgar_filing_index_url(cik: str, accession: str) -> str:
    """URL of the filing index page on SEC EDGAR for an accession number such as 0001045810-24-000029."""
    if not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession):
        raise InvalidRequestError(f"not an SEC accession number: {accession!r}")
    return f"{EDGAR_ARCHIVE}/{int(cik)}/{accession.replace('-', '')}/{accession}-index.htm"


DERIVATIONS = {
    "reported_standalone": "value = the three-month amount reported in the filing (SEC qtrs = 1)",
    "reported_instant": "value = the balance reported at period end (SEC qtrs = 0)",
    "ytd_difference": (
        "value = current year-to-date amount - prior year-to-date amount "
        "(e.g. six-month YTD - three-month YTD = second-quarter amount)"
    ),
}


@dataclass
class FinancialService:
    repository: FinancialRepository
    quality_dir: Path | None = None

    # -- validation -------------------------------------------------------------------------

    @staticmethod
    def normalize_cik(cik: str) -> str:
        if not CIK_PATTERN.fullmatch(cik):
            raise InvalidRequestError("cik must be 1-10 digits")
        normalized = str(int(cik))
        if normalized == "0":
            raise InvalidRequestError("cik must be positive")
        return normalized

    def _require_company(self, cik: str) -> dict[str, Any]:
        company = self.repository.company(self.normalize_cik(cik))
        if company is None:
            raise NotFoundError(f"company {cik} is not in the FinSight universe")
        return company

    # -- reads ------------------------------------------------------------------------------

    def health(self) -> dict[str, str]:
        self.repository.ping()
        return {"status": "ok", "database": "ok"}

    def companies(self) -> list[dict[str, Any]]:
        return self.repository.companies()

    def metrics(self) -> list[dict[str, Any]]:
        return self.repository.metrics()

    def facts(
        self, cik: str, metric: str | None = None, start: date | None = None, end: date | None = None
    ) -> dict[str, Any]:
        company = self._require_company(cik)
        if metric is not None:
            metric = metric.upper()
            if metric not in {row["metric_code"] for row in self.repository.metrics()}:
                raise InvalidRequestError(f"unknown metric {metric!r}")
        if start and end and start > end:
            raise InvalidRequestError("start must not be after end")
        return {**company, "facts": self.repository.facts(company["cik"], metric, start, end)}

    def provenance(self, fact_id: int) -> dict[str, Any]:
        fact = self.repository.fact(fact_id)
        if fact is None:
            raise NotFoundError(f"fact {fact_id} does not exist")
        sources = self.repository.fact_sources(fact_id)
        for source in sources:
            source["edgar_filing_index_url"] = edgar_filing_index_url(fact["cik"], source["source_adsh"])
        current = next((s["value"] for s in sources if s["source_role"] == "current_ytd"), None)
        prior = next((s["value"] for s in sources if s["source_role"] == "prior_ytd"), None)
        check = None
        if fact["calculation_method"] == "ytd_difference" and current is not None and prior is not None:
            check = {"current_ytd": current, "prior_ytd": prior, "difference": current - prior}
            check["matches_stored_value"] = check["difference"] == fact["value"]
        return {
            "fact": fact,
            "derivation": DERIVATIONS.get(fact["calculation_method"], fact["calculation_method"]),
            "arithmetic_check": check,
            "sources": sources,
        }

    def period_kpis(self, cik: str) -> dict[str, Any]:
        company = self._require_company(cik)
        return {**company, "periods": self.repository.period_kpis(company["cik"])}

    def ratios(self, cik: str) -> dict[str, Any]:
        company = self._require_company(cik)
        return {**company, "periods": self.repository.ratios(company["cik"])}

    def quality(self) -> dict[str, Any]:
        if self.quality_dir is None or not (self.quality_dir / "p5_summary.json").exists():
            raise NotFoundError("no data-quality report has been generated yet (run the quality stage)")
        summary = json.loads((self.quality_dir / "p5_summary.json").read_text(encoding="utf-8"))
        findings = pd.read_csv(self.quality_dir / "p5_findings.csv", dtype=str, keep_default_na=False)
        return {**summary, "findings": findings.to_dict(orient="records")}
