import json
from dataclasses import replace

import pytest

from finsight.io import file_sha256
from finsight.pipeline import STAGES, main, run_pipeline, select_stages
from finsight.settings import load_settings
from tests.conftest import TEST_DATABASE_URL
from tests.sec_fixtures import SYNTHETIC_COMPANIES


@pytest.fixture
def pipeline_settings(synthetic_sec_root, tmp_path):
    settings = load_settings(
        {"FINSIGHT_SEC_ROOT": str(synthetic_sec_root), "FINSIGHT_DATA_DIR": str(tmp_path / "data")}
    )
    return replace(settings, companies=SYNTHETIC_COMPANIES, database_url=f"sqlite:///{(tmp_path / 'p.db').as_posix()}")


def _manifest(settings, run_id):
    return json.loads((settings.runs_dir / run_id / "manifest.json").read_text(encoding="utf-8"))


def test_stage_selection():
    assert select_stages(None, None) == list(STAGES)
    assert select_stages("load,build", None) == ["build", "load"]
    assert select_stages(None, "kpis") == ["kpis", "quality", "ai_era"]
    with pytest.raises(ValueError, match="unknown stage"):
        select_stages("p9", None)
    with pytest.raises(ValueError, match="either"):
        select_stages("build", "load")


def test_build_stage_writes_manifest_with_hashes_and_no_secrets(pipeline_settings):
    settings = replace(pipeline_settings, database_url="postgresql+psycopg2://u:s3cret@db:5432/x")
    manifest = run_pipeline(settings, ["build"])

    assert manifest["status"] == "succeeded"
    build = manifest["stages"]["build"]
    assert build["metrics"]["facts"] > 0
    facts_path = settings.data_dir / "processed" / "financial_facts.csv"
    assert build["outputs"]["processed/financial_facts.csv"] == file_sha256(facts_path)
    assert sorted(manifest["sec_inputs"]) == ["2023q1", "2023q2", "2023q3", "2023q4", "2024q1", "2024q2"]
    assert manifest["sec_inputs"]["2023q1"]["num.txt"]["bytes"] > 0
    raw = (settings.runs_dir / manifest["run_id"] / "manifest.json").read_text(encoding="utf-8")
    assert "s3cret" not in raw
    assert manifest["config"]["database"] == "postgresql+psycopg2://u:***@db:5432/x"


def test_resume_skips_unchanged_stages_and_reruns_changed_outputs(pipeline_settings):
    first = run_pipeline(pipeline_settings, ["build", "load"])
    run_id = first["run_id"]

    resumed = run_pipeline(pipeline_settings, ["build", "load"], resume_run_id=run_id)
    assert resumed["stages"]["build"].get("skipped") is True
    assert resumed["stages"]["load"].get("skipped") is True

    (pipeline_settings.processed_dir / "companies.csv").write_text("tampered\n", encoding="utf-8")
    rerun = run_pipeline(pipeline_settings, ["build"], resume_run_id=run_id)
    assert not rerun["stages"]["build"].get("skipped")
    assert "tampered" not in (pipeline_settings.processed_dir / "companies.csv").read_text(encoding="utf-8")


def test_load_from_artifacts_in_a_separate_run_is_a_no_op_after_a_build_and_load(pipeline_settings):
    run_pipeline(pipeline_settings, ["build", "load"])
    second = run_pipeline(pipeline_settings, ["load"])  # reads the CSV artifacts, not the in-memory build
    metrics = second["stages"]["load"]["metrics"]
    assert metrics["facts_inserted"] == metrics["facts_updated"] == metrics["facts_deleted"] == 0
    assert metrics["facts_unchanged"] > 0


def test_failed_stage_is_recorded_and_returns_exit_code_1(pipeline_settings, monkeypatch):
    # The P3 views use PostgreSQL syntax, so on SQLite the views stage fails after load succeeded.
    with pytest.raises(Exception):  # noqa: B017 - any driver error
        run_pipeline(pipeline_settings, ["build", "load", "views"])
    manifests = list(pipeline_settings.runs_dir.glob("*/manifest.json"))
    manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert manifest["stages"]["load"]["status"] == "succeeded"
    assert manifest["stages"]["views"]["status"] == "failed"
    assert manifest["stages"]["views"]["error"]

    monkeypatch.setattr("finsight.pipeline.get_settings", lambda: pipeline_settings)
    assert main(["--stages", "views"]) == 1


@pytest.mark.postgres
def test_full_pipeline_on_postgres_passes_quality_audit(pg_engine, pipeline_settings):
    settings = replace(pipeline_settings, database_url=TEST_DATABASE_URL)
    manifest = run_pipeline(settings, list(STAGES))
    assert manifest["status"] == "succeeded"
    assert manifest["stages"]["quality"]["metrics"]["findings.FAILURE"] == 0
    assert (settings.analytics_dir / "ai_era_company_trajectories.csv").exists()
