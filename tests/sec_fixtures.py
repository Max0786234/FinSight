"""Synthetic SEC Financial Statement Data Set fixtures.

Writes tiny ``sub.txt / num.txt / pre.txt / tag.txt`` quarter folders with the real SEC column
layout, so the normalizer, loader, SQL views and quality audit can be tested without the
8 GB public download. All companies, accessions and amounts below are FICTIONAL test values.

Scenario coverage
-----------------
ALPHA TEST CORP (CIK 1111111) - calendar fiscal year
  * Q1 10-Q: standalone flows; a segment-level revenue fact and a prior-year comparative that
    must both be ignored; cash presented under a non-accepted label (so CASH stays missing).
  * Q2 10-Q: revenue reported standalone; operating cash flow and CapEx only as YTD (derived).
  * Q3 10-Q, then a later 10-Q/A for the same period: the amendment's values must win.
  * FY 10-K: annual (qtrs=4) flows must NOT become Q4 values; balance-sheet instants are kept.
  * next-year Q1 10-Q: two revenue tags compete; the priority-10 tag must win.
JANUARY FISCAL CORP (CIK 2222222) - NVIDIA-shaped fiscal calendar
  * 10-K labelled fy=2022 (period 2023-01-31), 10-Qs labelled fy=2024, 10-K labelled fy=2023
    (period 2024-01-31): SEC ``fy`` is NOT a monotonic time index.
  * Q2 10-Q carries two conflicting same-priority operating-income facts: must stay unavailable.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

SUB_COLUMNS = [
    "adsh", "cik", "name", "sic", "countryba", "stprba", "cityba", "zipba",
    "form", "period", "fy", "fp", "filed", "accepted", "instance",
]  # fmt: skip
NUM_COLUMNS = ["adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg", "value", "footnote"]
PRE_COLUMNS = ["adsh", "report", "line", "stmt", "inpth", "rfile", "tag", "version", "plabel", "negating"]
TAG_COLUMNS = ["tag", "version", "custom", "abstract", "datatype", "iord", "crdr", "tlabel", "doc"]

ALPHA_CIK = "1111111"
JANUARY_CIK = "2222222"
SYNTHETIC_COMPANIES = {ALPHA_CIK: "ALPHA TEST CORP", JANUARY_CIK: "JANUARY FISCAL CORP"}

GAAP = "us-gaap/2023"
STATEMENT = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": ("IS", "Total revenue"),
    "Revenues": ("IS", "Revenues"),
    "OperatingIncomeLoss": ("IS", "Operating income"),
    "NetIncomeLoss": ("IS", "Net income"),
    "ResearchAndDevelopmentExpense": ("IS", "Research and development"),
    "NetCashProvidedByUsedInOperatingActivities": ("CF", "Net cash provided by operating activities"),
    "PaymentsToAcquirePropertyPlantAndEquipment": ("CF", "Capital expenditures"),
    "Assets": ("BS", "Total assets"),
    "Liabilities": ("BS", "Total liabilities"),
    "CashAndCashEquivalentsAtCarryingValue": ("BS", "Cash and cash equivalents"),
}
REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"


@dataclass
class Filing:
    folder: str
    adsh: str
    cik: str
    form: str
    fy: int
    fp: str
    period: str
    filed: str
    facts: list[dict[str, str]] = field(default_factory=list)
    label_overrides: dict[tuple[str, str], str] = field(default_factory=dict)

    def fact(self, tag: str, qtrs: int, value: str, *, ddate: str | None = None, version: str = GAAP,
             segments: str = "", uom: str = "USD") -> Filing:  # fmt: skip
        self.facts.append(
            {
                "adsh": self.adsh,
                "tag": tag,
                "version": version,
                "ddate": ddate or self.period,
                "qtrs": str(qtrs),
                "uom": uom,
                "segments": segments,
                "coreg": "",
                "value": value,
                "footnote": "",
            }  # fmt: skip
        )
        return self

    def instants(self, assets: str, liabilities: str, cash: str) -> Filing:
        return (
            self.fact("Assets", 0, assets)
            .fact("Liabilities", 0, liabilities)
            .fact("CashAndCashEquivalentsAtCarryingValue", 0, cash)
        )


def scenario_filings() -> list[Filing]:
    a = ALPHA_CIK
    j = JANUARY_CIK
    filings = [
        # ---------------- ALPHA TEST CORP (calendar year) ----------------
        Filing("2023q2", "0001111111-23-000001", a, "10-Q", 2023, "Q1", "20230331", "20230505")
        .fact(REVENUE, 1, "1000")
        .fact(REVENUE, 1, "600", segments="Geography=US")  # segment component: ignored
        .fact(REVENUE, 1, "900", ddate="20220331")  # prior-year comparative: ignored
        .fact("OperatingIncomeLoss", 1, "200")
        .fact("NetIncomeLoss", 1, "150")
        .fact("ResearchAndDevelopmentExpense", 1, "100")
        .fact("NetCashProvidedByUsedInOperatingActivities", 1, "300")
        .fact("PaymentsToAcquirePropertyPlantAndEquipment", 1, "50")
        .instants("5000", "3000", "800"),
        Filing("2023q3", "0001111111-23-000002", a, "10-Q", 2023, "Q2", "20230630", "20230804")
        .fact(REVENUE, 1, "1100")
        .fact(REVENUE, 2, "2100")
        .fact("OperatingIncomeLoss", 1, "220")
        .fact("NetIncomeLoss", 1, "160")
        .fact("ResearchAndDevelopmentExpense", 1, "105")
        .fact("NetCashProvidedByUsedInOperatingActivities", 2, "650")  # YTD only -> 350
        .fact("PaymentsToAcquirePropertyPlantAndEquipment", 2, "110")  # YTD only -> 60
        .instants("5200", "3100", "850"),
        Filing("2023q4", "0001111111-23-000003", a, "10-Q", 2023, "Q3", "20230930", "20231103")
        .fact(REVENUE, 1, "1200")
        .fact("OperatingIncomeLoss", 1, "240")
        .fact("NetIncomeLoss", 1, "170")
        .fact("ResearchAndDevelopmentExpense", 1, "110")
        .fact("NetCashProvidedByUsedInOperatingActivities", 3, "1000")
        .fact("PaymentsToAcquirePropertyPlantAndEquipment", 3, "175")
        .instants("5400", "3200", "900"),
        # Amendment of the Q3 10-Q filed later in the same quarter: its values must win.
        Filing("2023q4", "0001111111-23-000004", a, "10-Q/A", 2023, "Q3", "20230930", "20231201")
        .fact(REVENUE, 1, "1250")
        .fact("OperatingIncomeLoss", 1, "245")
        .fact("NetIncomeLoss", 1, "172")
        .fact("ResearchAndDevelopmentExpense", 1, "110")
        .fact("NetCashProvidedByUsedInOperatingActivities", 3, "1000")
        .fact("PaymentsToAcquirePropertyPlantAndEquipment", 3, "175")
        .instants("5400", "3200", "900"),
        Filing("2024q1", "0001111111-24-000001", a, "10-K", 2023, "FY", "20231231", "20240215")
        .fact(REVENUE, 4, "4800")  # annual flow: must not become a Q4 value
        .fact("NetCashProvidedByUsedInOperatingActivities", 4, "1400")
        .instants("5600", "3300", "950"),
        Filing("2024q2", "0001111111-24-000002", a, "10-Q", 2024, "Q1", "20240331", "20240503")
        .fact(REVENUE, 1, "1300")
        .fact("Revenues", 1, "1299")  # lower-priority revenue tag: must lose
        .fact("OperatingIncomeLoss", 1, "260")
        .fact("NetIncomeLoss", 1, "190")
        .fact("ResearchAndDevelopmentExpense", 1, "120")
        .fact("NetCashProvidedByUsedInOperatingActivities", 1, "320")
        .fact("PaymentsToAcquirePropertyPlantAndEquipment", 1, "55")
        .instants("5800", "3400", "1000"),
        # ---------------- JANUARY FISCAL CORP (NVIDIA-shaped) ----------------
        Filing("2023q1", "0002222222-23-000001", j, "10-K", 2022, "FY", "20230131", "20230224")
        .fact(REVENUE, 4, "2700")
        .instants("4000", "2000", "500"),
        Filing("2023q2", "0002222222-23-000002", j, "10-Q", 2024, "Q1", "20230430", "20230526")
        .fact(REVENUE, 1, "700")
        .fact("OperatingIncomeLoss", 1, "140")
        .fact("NetIncomeLoss", 1, "120")
        .instants("4400", "2100", "550"),
        Filing("2023q3", "0002222222-23-000003", j, "10-Q", 2024, "Q2", "20230731", "20230828")
        .fact(REVENUE, 1, "800")
        .fact("OperatingIncomeLoss", 1, "170")
        .fact("OperatingIncomeLoss", 1, "175", version="us-gaap/2022")  # conflicting same priority
        .fact("NetIncomeLoss", 1, "140")
        .instants("4900", "2200", "600"),
        Filing("2023q4", "0002222222-23-000004", j, "10-Q", 2024, "Q3", "20231031", "20231121")
        .fact(REVENUE, 1, "900")
        .fact("OperatingIncomeLoss", 1, "200")
        .fact("NetIncomeLoss", 1, "160")
        .instants("5400", "2300", "650"),
        Filing("2024q1", "0002222222-24-000001", j, "10-K", 2023, "FY", "20240131", "20240221")
        .fact(REVENUE, 4, "3500")
        .instants("6500", "2600", "700"),
        Filing("2024q2", "0002222222-24-000002", j, "10-Q", 2025, "Q1", "20240430", "20240529")
        .fact(REVENUE, 1, "1000")
        .fact("OperatingIncomeLoss", 1, "250")
        .fact("NetIncomeLoss", 1, "210")
        .instants("7700", "2800", "800"),
    ]
    # Cash presented under a label that is not in the controlled vocabulary: CASH stays missing.
    filings[0].label_overrides[("CashAndCashEquivalentsAtCarryingValue", GAAP)] = (
        "Cash, cash equivalents and restricted cash"
    )
    return filings


def _write_tsv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def write_synthetic_sec_root(root: Path, filings: list[Filing] | None = None) -> Path:
    """Write the scenario into ``root/<quarter>/{sub,num,pre,tag}.txt`` and return ``root``."""
    filings = scenario_filings() if filings is None else filings
    folders = sorted({filing.folder for filing in filings})
    for folder in folders:
        target = root / folder
        target.mkdir(parents=True, exist_ok=True)
        in_folder = [filing for filing in filings if filing.folder == folder]
        subs, nums, pres, tags = [], [], [], {}
        for filing in in_folder:
            subs.append(
                {
                    "adsh": filing.adsh,
                    "cik": filing.cik,
                    "name": SYNTHETIC_COMPANIES[filing.cik],
                    "sic": "7372",
                    "countryba": "US",
                    "form": filing.form,
                    "period": filing.period,
                    "fy": str(filing.fy),
                    "fp": filing.fp,
                    "filed": filing.filed,
                    "accepted": f"{filing.filed[:4]}-{filing.filed[4:6]}-{filing.filed[6:]} 16:00:00.0",
                    "instance": f"{filing.adsh}.xml",
                }  # fmt: skip
            )
            nums.extend(filing.facts)
            seen = set()
            for line, fact in enumerate(filing.facts, start=1):
                key = (fact["tag"], fact["version"])
                tags[key] = {"tag": fact["tag"], "version": fact["version"], "custom": "0",
                             "abstract": "0", "datatype": "monetary", "iord": "D", "tlabel": fact["tag"]}  # fmt: skip
                if key in seen:
                    continue
                seen.add(key)
                statement, label = STATEMENT[fact["tag"]]
                pres.append(
                    {
                        "adsh": filing.adsh,
                        "report": "2",
                        "line": str(line),
                        "stmt": statement,
                        "inpth": "0",
                        "rfile": "H",
                        "tag": fact["tag"],
                        "version": fact["version"],
                        "plabel": filing.label_overrides.get(key, label),
                        "negating": "0",
                    }  # fmt: skip
                )
        _write_tsv(target / "sub.txt", SUB_COLUMNS, subs)
        _write_tsv(target / "num.txt", NUM_COLUMNS, nums)
        _write_tsv(target / "pre.txt", PRE_COLUMNS, pres)
        _write_tsv(target / "tag.txt", TAG_COLUMNS, list(tags.values()))
    return root
