"""StudentData.csv must have the same shape as dbo.StudentData in SQL Server."""

import csv
import re

import pytest

from datagen.generate import Config, generate
from pipeline import export, run as pipeline_run
from pipeline.config import ROOT


def sql_server_columns():
    """Column names of dbo.StudentData, read from the SQL Server setup script."""
    sql = (ROOT / "sql" / "sqlserver" / "01_setup.sql").read_text()
    body = re.search(r"CREATE TABLE dbo\.StudentData \((.*?)\n\);", sql, re.S).group(1)
    return [line.split()[0] for line in body.strip().splitlines()
            if line.strip() and not line.strip().startswith("CONSTRAINT")]


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    base = tmp_path_factory.mktemp("export")
    m = generate(Config(seed=9, academies=4, mean_pupils=60), base / "exports", base / "truth")
    db = base / "w.duckdb"
    pipeline_run.run_many(base / "exports", db)
    out = base / "StudentData.csv"
    n = export.export_student_data(db, out)
    with open(out, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return m, n, rows


@pytest.mark.slow
def test_columns_match_sql_server(exported):
    _, _, rows = exported
    assert list(rows[0].keys()) == sql_server_columns() == export.COLUMNS


@pytest.mark.slow
def test_rows_are_clean_and_unique(exported):
    m, n, rows = exported
    assert n == len(rows) == m["rows"] - m["duplicate_rows"] - sum(m["bad_rows"].values())
    assert len({(r["SnapshotDate"], r["PupilID"]) for r in rows}) == len(rows)
    assert all(r["AcademyName"] == r["AcademyName"].upper() and not re.search(r"-[A-Z]{2}$", r["AcademyName"])
               for r in rows)
    assert all(r["PupilID"].isdigit() for r in rows)
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["SnapshotDate"]) for r in rows)
    assert {r["Stream"] for r in rows} <= set("ABCDEFGH") | {""}
    