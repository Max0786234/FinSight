import pytest

from finsight.ingestion.sec_loader import describe_xbrl_relationships, load_sec_table
from tests.conftest import SEC_ROOT


@pytest.mark.sec_data
def test_sub_file_has_expected_headers():
    sub = load_sec_table(SEC_ROOT / "2023q1" / "sub.txt")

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


@pytest.mark.sec_data
def test_selected_company_metadata_is_readable():
    sub = load_sec_table(SEC_ROOT / "2023q1" / "sub.txt")
    sample = sub.iloc[0].to_dict()

    assert isinstance(sample.get("adsh"), str)
    assert isinstance(sample.get("name"), str)
    assert isinstance(sample.get("cik"), (int, str))


def test_quarter_discovery_and_reader_on_synthetic_layout(synthetic_sec_root):
    from finsight.ingestion.sec_loader import get_quarter_directories

    quarters = get_quarter_directories(synthetic_sec_root)
    assert [quarter.name for quarter in quarters] == ["2023q1", "2023q2", "2023q3", "2023q4", "2024q1", "2024q2"]
    sub = load_sec_table(quarters[0] / "sub.txt")
    assert {"adsh", "cik", "form", "period", "fy", "fp", "filed"}.issubset(sub.columns)


def test_missing_sec_file_raises_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="SEC file not found"):
        load_sec_table(tmp_path / "2023q1" / "sub.txt")
