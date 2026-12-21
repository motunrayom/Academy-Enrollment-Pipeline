"""Export the StudentData table to CSV, for Power BI before SQL Server is set up.

    python -m pipeline.export                       # -> data/StudentData.csv
    python -m pipeline.export --out C:/data/StudentData.csv

The file has exactly the columns of dbo.StudentData in SQL Server, so a report
built on it switches to SQL Server by changing only its source.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

from .config import DEFAULT_DB, ROOT

DEFAULT_OUT = ROOT / "data" / "StudentData.csv"

COLUMNS = ["SnapshotDate", "AcademyName", "PupilID", "FirstName", "MiddleName",
           "LastName", "Status", "GradeId", "GradeName", "Stream"]


def export_student_data(db_path: str | Path = DEFAULT_DB, out: str | Path = DEFAULT_OUT) -> int:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = ", ".join(COLUMNS)
    with duckdb.connect(str(db_path), read_only=True) as con:
        con.execute(
            f"COPY (SELECT {cols} FROM StudentData ORDER BY SnapshotDate, AcademyName, PupilID) "
            f"TO '{out.as_posix()}' (FORMAT csv, HEADER, DATEFORMAT '%Y-%m-%d')"
        )
        return con.execute("SELECT COUNT(*) FROM StudentData").fetchone()[0]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Export StudentData to CSV.")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    n = export_student_data(args.db, args.out)
    print(f"{n:,} rows -> {Path(args.out).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
