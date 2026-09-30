from pathlib import Path

import pandas as pd

from finsight.ingestion.sec_loader import describe_xbrl_relationships, load_sec_table


DATA_DIR = Path(__file__).resolve().parents[1]


def test_sub_file_has_expected_headers():
    sub = load_sec_table(DATA_DIR / "2023q1" / "sub.txt")

    expected = {
        "adsh",
        "cik",
        "name",
        "sic",
        "countryba",
        "stprba",
        "form",
        "period",
        "fy",
        "fp",
        "filed",
        "accepted",
        "instance",
    }

    assert not sub.empty
    assert expected.issubset(set(sub.columns))


def test_xbrl_relationships_are_documented():
    relationships = describe_xbrl_relationships()

    assert "SUB" in relationships
    assert "NUM" in relationships
    assert "TAG" in relationships
    assert "PRE" in relationships
    assert relationships["SUB"]["key"] == "adsh"
    assert relationships["NUM"]["key"] == "adsh, tag, version, ddate, qtrs, uom"


def test_selected_company_metadata_is_readable():
    sub = load_sec_table(DATA_DIR / "2023q1" / "sub.txt")
    sample = sub.iloc[0].to_dict()

    assert isinstance(sample.get("adsh"), str)
    assert isinstance(sample.get("name"), str)
    assert isinstance(sample.get("cik"), (int, str))
