import pytest
from sqlalchemy.engine import URL

from finsight.settings import ConfigurationError, load_company_universe, load_settings


def test_defaults_resolve_inside_the_project(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "companies.toml").write_text('[[company]]\ncik = "1"\nname = "A"\n', encoding="utf-8")
    settings = load_settings({}, project_root=tmp_path)
    assert settings.sec_root == tmp_path.resolve()
    assert settings.data_dir == (tmp_path / "data").resolve()
    assert settings.analytics_dir == (tmp_path / "data" / "analytics").resolve()
    assert settings.companies == {"1": "A"}
    assert settings.database_url is None


def test_relative_paths_are_relative_to_project_root_not_cwd(tmp_path, monkeypatch):
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "u.toml").write_text('[[company]]\ncik = "7"\nname = "B"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)
    settings = load_settings(
        {"FINSIGHT_DATA_DIR": "out", "FINSIGHT_SEC_ROOT": "sec", "FINSIGHT_COMPANIES_FILE": "cfg/u.toml"},
        project_root=tmp_path,
    )
    assert settings.data_dir == (tmp_path / "out").resolve()
    assert settings.sec_root == (tmp_path / "sec").resolve()
    assert settings.companies == {"7": "B"}


def test_database_url_from_parts_keeps_password_out_of_repr():
    settings = load_settings({"DB_PASSWORD": "pa:ss@word", "DB_HOST": "db", "DB_NAME": "fin"})
    assert isinstance(settings.database_url, URL)
    assert settings.database_url.password == "pa:ss@word"  # URL.create escapes special characters
    assert "pa:ss@word" not in repr(settings)
    assert load_settings({"FINSIGHT_DATABASE_URL": "sqlite://", "DB_PASSWORD": "x"}).database_url == "sqlite://"


def test_missing_database_is_a_clear_configuration_error():
    with pytest.raises(ConfigurationError, match="FINSIGHT_DATABASE_URL"):
        load_settings({}).require_database_url()


def test_invalid_log_format_is_rejected():
    with pytest.raises(ConfigurationError, match="FINSIGHT_LOG_FORMAT"):
        load_settings({"FINSIGHT_LOG_FORMAT": "xml"})


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('[[company]]\ncik = "12a"\nname = "X"\n', "Invalid CIK"),
        ('[[company]]\ncik = "1"\nname = "X"\n[[company]]\ncik = "1"\nname = "Y"\n', "uplicate"),
        ("", "No companies"),
    ],
)
def test_company_universe_validation(tmp_path, body, message):
    path = tmp_path / "c.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ConfigurationError, match=message):
        load_company_universe(path)


def test_shipped_universe_is_the_twelve_documented_companies():
    universe = load_company_universe()
    assert len(universe) == 12
    assert universe["1045810"] == "NVIDIA CORP"
