"""End-to-end runs against a throwaway DuckDB file."""

import duckdb
import pandas as pd
import pytest

from pipeline import run as pipeline_run
from datagen.generate import Config, generate

from .conftest import COLUMNS


def query(db, sql):
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(sql).fetchall()


def test_end_to_end(sample_file, tmp_path):
    db = tmp_path / "w.duckdb"
    summary = pipeline_run.run(sample_file, db)
    assert summary["status"] == "COMPLETED"
    assert summary["rows_loaded"] == 6
    assert query(db, "SELECT COUNT(*) FROM dim_academy") == [(2,)]
    assert query(db, "SELECT status FROM etl_run") == [("COMPLETED",)]
    assert query(db, "SELECT COUNT(*) FROM etl_step_log WHERE status = 'COMPLETED'") == [(4,)]


def test_movements(sample_file, tmp_path):
    db = tmp_path / "w.duckdb"
    pipeline_run.run(sample_file, db)
    moves = dict(query(db, "SELECT movement, COUNT(*) FROM v_pupil_movement GROUP BY 1"))
    assert moves == {"joined": 1, "left": 1, "grade_changed": 1, "status_changed": 1}
    assert query(db, "SELECT grade_direction FROM v_pupil_movement WHERE movement = 'grade_changed'") == [("promoted",)]


def test_rerun_is_idempotent(sample_file, tmp_path):
    db = tmp_path / "w.duckdb"
    pipeline_run.run(sample_file, db)
    pipeline_run.run(sample_file, db)
    assert query(db, "SELECT COUNT(*) FROM fact_pupil_snapshot") == [(6,)]
    assert query(db, "SELECT COUNT(*) FROM dim_academy") == [(2,)]
    assert query(db, "SELECT COUNT(*) FROM etl_run") == [(2,)]


def test_new_file_extends_history(sample_file, tmp_path):
    db = tmp_path / "w.duckdb"
    pipeline_run.run(sample_file, db)
    later = tmp_path / "later.csv"
    pd.DataFrame(
        [["2025-02-05", "Tawoni-TA", "100000005", "Ruth", None, "Apio", "Allowed In Class", "5", "Primary 4", "A"]],
        columns=COLUMNS,
    ).to_csv(later, index=False)
    pipeline_run.run(later, db)
    assert query(db, "SELECT COUNT(DISTINCT date_key), COUNT(*) FROM fact_pupil_snapshot") == [(3, 7)]
    assert query(db, "SELECT COUNT(*) FROM dim_academy") == [(3,)]


def test_failed_run_is_logged(tmp_path):
    bad = tmp_path / "bad.csv"
    pd.DataFrame({"SnapshotDate": ["2025-02-03"]}).to_csv(bad, index=False)
    db = tmp_path / "w.duckdb"
    with pytest.raises(Exception):
        pipeline_run.run(bad, db)
    status, message = query(db, "SELECT status, message FROM etl_run")[0]
    assert status == "FAILED"
    assert "missing columns" in message
    assert query(db, "SELECT step, status FROM etl_step_log") == [("extract", "FAILED")]


@pytest.fixture(scope="module")
def generated_year(tmp_path_factory):
    """A small synthetic year (8 academies) loaded month by month, plus its truth."""
    base = tmp_path_factory.mktemp("year")
    manifest = generate(Config(seed=11, academies=8, mean_pupils=90), base / "exports", base / "truth")
    db = base / "w.duckdb"
    pipeline_run.run_many(base / "exports", db)
    truth = pd.read_csv(base / "truth" / "pupils.csv", dtype=str)
    return db, manifest, truth


@pytest.mark.slow
def test_generated_year_row_counts(generated_year):
    db, m, _ = generated_year
    expected = m["rows"] - m["duplicate_rows"] - sum(m["bad_rows"].values())
    assert query(db, "SELECT COUNT(*) FROM fact_pupil_snapshot") == [(expected,)]
    assert query(db, "SELECT COUNT(*) FROM dim_date") == [(m["snapshot_dates"],)]
    rejected = dict(query(db, "SELECT reason, COUNT(*) FROM etl_rejected_row GROUP BY 1"))
    assert rejected == {k: v for k, v in m["bad_rows"].items() if v}
    assert query(db, "SELECT COUNT(*) FROM etl_run WHERE status <> 'COMPLETED'") == [(0,)]


@pytest.mark.slow
def test_generated_year_academies(generated_year):
    db, m, _ = generated_year
    assert dict(query(db, "SELECT academy_name, academy_code FROM dim_academy")) == m["academy_codes"]
    stopped = query(db, "SELECT academy_name, CAST(last_snapshot AS VARCHAR) FROM v_academy_reporting WHERE stopped_reporting")
    assert stopped == [(m["closed_academy"]["name"], m["closed_academy"]["last_date"])]


@pytest.mark.slow
def test_generated_year_names_match_truth(generated_year):
    db, _, truth = generated_year
    with duckdb.connect(str(db), read_only=True) as con:
        loaded = con.execute("SELECT pupil_id, first_name, middle_name, last_name FROM dim_pupil").df()
    merged = truth.merge(loaded, on="pupil_id", suffixes=("_truth", "_loaded"))
    assert len(merged) == len(loaded)
    for col in ["first_name", "middle_name", "last_name"]:
        a, b = merged[f"{col}_truth"], merged[f"{col}_loaded"]
        assert ((a == b) | (a.isna() & b.isna())).all(), col


@pytest.mark.slow
def test_generated_year_flags(generated_year):
    db, m, _ = generated_year
    missing = [str(d) for (d,) in query(db, "SELECT missing_date FROM v_missing_export_days ORDER BY 1")]
    assert missing == m["outage_dates"]
    stale = query(db, "SELECT SUM(rows_affected) FROM etl_data_quality WHERE rule = 'graduated_outside_final_grade'")
    assert stale == [(m["stale_graduated_rows"],)]
    pairs = {tuple(sorted(p)) for p in query(db, "SELECT pupil_id_1, pupil_id_2 FROM v_possible_duplicate_registrations")}
    assert {tuple(sorted(p)) for p in m["duplicate_registrations"]} <= pairs


@pytest.mark.slow
def test_generated_year_rollover(generated_year):
    db, m, _ = generated_year
    day = m["rollover"]["date"]
    moves = dict(query(db, f"SELECT grade_direction, COUNT(*) FROM v_pupil_movement "
                           f"WHERE snapshot_date = DATE '{day}' AND movement = 'grade_changed' GROUP BY 1"))
    assert moves == {"promoted": m["rollover"]["promoted"]}
