"""Read-only HTTP API over the FinSight database (FastAPI).

    uvicorn finsight.api:app            # or: python -m finsight.api
    open http://127.0.0.1:8000/docs     # interactive OpenAPI documentation

Thin by design: routing, parameter parsing and status codes only. Validation and provenance logic
live in ``finsight.services``; SQL lives in ``finsight.repository``. There are no write endpoints;
data changes only through the pipeline. Monetary values are serialised as JSON strings so that
exact NUMERIC(30, 6) amounts never pass through binary floating point.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_serializer
from sqlalchemy.exc import SQLAlchemyError

from finsight.database import create_configured_engine
from finsight.repository import FinancialRepository
from finsight.services import FinancialService, InvalidRequestError, NotFoundError
from finsight.settings import get_settings

app = FastAPI(
    title="FinSight API",
    version="1.0.0",
    description=(
        "Read-only access to standardized quarterly SEC financial facts, their filing provenance, "
        "period KPIs and the latest data-quality report. Amounts are exact decimals encoded as strings."
    ),
)


class _Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Company(_Model):
    cik: str
    company: str
    period_count: int
    first_period_end: date | None
    last_period_end: date | None


class Metric(_Model):
    metric_code: str
    data_type: str
    description: str


class Fact(_Model):
    fact_id: int
    fiscal_year: int
    fiscal_quarter: str
    period_end: date
    metric_code: str
    data_type: str
    value: Decimal
    unit: str
    calculation_method: str
    source_tag: str
    taxonomy_version: str
    source_adsh: str

    @field_serializer("value")
    def _money(self, value: Decimal) -> str:
        return str(value)


class CompanyFacts(_Model):
    cik: str
    company: str
    facts: list[Fact]


class Source(_Model):
    source_role: str
    source_adsh: str
    source_tag: str
    taxonomy_version: str
    ddate: date
    qtrs: int
    unit: str
    value: Decimal
    edgar_filing_index_url: str

    @field_serializer("value")
    def _money(self, value: Decimal) -> str:
        return str(value)


class ProvenanceFact(Fact):
    cik: str
    company: str


class ArithmeticCheck(_Model):
    current_ytd: Decimal
    prior_ytd: Decimal
    difference: Decimal
    matches_stored_value: bool

    @field_serializer("current_ytd", "prior_ytd", "difference")
    def _money(self, value: Decimal) -> str:
        return str(value)


class Provenance(_Model):
    fact: ProvenanceFact
    derivation: str
    arithmetic_check: ArithmeticCheck | None
    sources: list[Source]


class CompanyPeriods(_Model):
    cik: str
    company: str
    periods: list[dict[str, Any]]

    @field_serializer("periods")
    def _periods(self, periods: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in row.items()} for row in periods]


class Quality(_Model):
    generated_at: str
    overall_status: str
    counts: dict[str, int]
    finding_count: int
    findings: list[dict[str, str]]


@lru_cache(maxsize=1)
def _engine():
    return create_configured_engine(get_settings())


def get_service() -> Iterator[FinancialService]:
    yield FinancialService(FinancialRepository(_engine()), get_settings().quality_dir)


Service = Annotated[FinancialService, Depends(get_service)]
Cik = Annotated[str, Path(description="SEC Central Index Key, digits only (leading zeros allowed)")]


@app.exception_handler(NotFoundError)
def _not_found(_request, error: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(error)})


@app.exception_handler(InvalidRequestError)
def _invalid(_request, error: InvalidRequestError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.get("/health", tags=["system"])
def health(service: Service) -> dict[str, str]:
    try:
        return service.health()
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="database unavailable") from error


@app.get("/companies", response_model=list[Company], tags=["reference"])
def companies(service: Service) -> list[dict[str, Any]]:
    return service.companies()


@app.get("/metrics", response_model=list[Metric], tags=["reference"])
def metrics(service: Service) -> list[dict[str, Any]]:
    return service.metrics()


@app.get("/companies/{cik}/facts", response_model=CompanyFacts, tags=["facts"])
def company_facts(
    service: Service,
    cik: Cik,
    metric: Annotated[str | None, Query(description="metric code, e.g. REVENUE")] = None,
    start: Annotated[date | None, Query(description="first period_end to include")] = None,
    end: Annotated[date | None, Query(description="last period_end to include")] = None,
) -> dict[str, Any]:
    return service.facts(cik, metric, start, end)


@app.get("/facts/{fact_id}/provenance", response_model=Provenance, tags=["facts"])
def fact_provenance(service: Service, fact_id: Annotated[int, Path(ge=1)]) -> dict[str, Any]:
    return service.provenance(fact_id)


@app.get("/companies/{cik}/kpis", response_model=CompanyPeriods, tags=["analytics"])
def company_kpis(service: Service, cik: Cik) -> dict[str, Any]:
    return service.period_kpis(cik)


@app.get("/companies/{cik}/ratios", response_model=CompanyPeriods, tags=["analytics"])
def company_ratios(service: Service, cik: Cik) -> dict[str, Any]:
    """Free cash flow, R&D and CapEx intensity, liabilities/assets and cash/liabilities per period."""
    return service.ratios(cik)


@app.get("/quality", response_model=Quality, tags=["quality"])
def quality(service: Service) -> dict[str, Any]:
    return service.quality()


def main() -> None:
    import uvicorn

    uvicorn.run("finsight.api:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
