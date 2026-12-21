"""Load cleaned snapshots into the DuckDB star schema."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from .config import SQL_DIR


def connect(db_path: str | Path) -> duckdb.DuckDBPyConnection:
    db_path = Path(db_path)
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute((SQL_DIR / "schema.sql").read_text())
    return con


def create_views(con: duckdb.DuckDBPyConnection) -> None:
    con.execute((SQL_DIR / "views.sql").read_text())


def load_snapshots(con: duckdb.DuckDBPyConnection, clean: pd.DataFrame, grades: pd.DataFrame, run_id: int) -> int:
    """Replace every snapshot date present in ``clean`` and refresh the dimensions.

    Loading is by snapshot date: dates in the new file overwrite what the
    warehouse had for those dates, other dates are left alone. Re-running the
    same file is therefore safe, and a file with new days extends history.
    Runs in one transaction; on error nothing is changed.
    """
    con.register("stg_clean", clean)
    con.register("stg_grades", grades)
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(
            """
            INSERT INTO dim_grade
            SELECT grade_id, grade_name, grade_order, school_level FROM stg_grades
            ON CONFLICT (grade_key) DO UPDATE SET
                grade_name = excluded.grade_name,
                grade_order = excluded.grade_order,
                school_level = excluded.school_level
            """
        )
        con.execute(
            """
            INSERT INTO dim_date
            SELECT DISTINCT
                CAST(strftime(snapshot_date, '%Y%m%d') AS INTEGER),
                snapshot_date,
                dayname(snapshot_date),
                weekofyear(snapshot_date),
                monthname(snapshot_date),
                year(snapshot_date),
                isodow(snapshot_date) IN (6, 7)
            FROM stg_clean
            ON CONFLICT (date_key) DO NOTHING
            """
        )
        con.execute(
            """
            INSERT INTO dim_academy
            SELECT nextval('seq_academy_key'), academy_name, academy_code
            FROM (
                SELECT academy_name, MAX(academy_code) AS academy_code
                FROM stg_clean
                WHERE academy_name NOT IN (SELECT academy_name FROM dim_academy)
                GROUP BY academy_name
                ORDER BY academy_name
            )
            """
        )
        con.execute(
            """
            UPDATE dim_academy a SET academy_code = s.academy_code
            FROM (SELECT academy_name, MAX(academy_code) AS academy_code
                  FROM stg_clean GROUP BY academy_name) s
            WHERE a.academy_name = s.academy_name
              AND a.academy_code IS NULL AND s.academy_code IS NOT NULL
            """
        )
        # Names come from each pupil's most recent snapshot.
        con.execute(
            """
            INSERT INTO dim_pupil
            SELECT pupil_id, first_name, middle_name, last_name,
                   NULLIF(concat_ws(' ', first_name, middle_name, last_name), ''),
                   snapshot_date
            FROM stg_clean
            QUALIFY ROW_NUMBER() OVER (PARTITION BY pupil_id ORDER BY snapshot_date DESC) = 1
            ON CONFLICT (pupil_id) DO UPDATE SET
                first_name  = CASE WHEN excluded.last_seen >= dim_pupil.last_seen THEN excluded.first_name  ELSE dim_pupil.first_name  END,
                middle_name = CASE WHEN excluded.last_seen >= dim_pupil.last_seen THEN excluded.middle_name ELSE dim_pupil.middle_name END,
                last_name   = CASE WHEN excluded.last_seen >= dim_pupil.last_seen THEN excluded.last_name   ELSE dim_pupil.last_name   END,
                full_name   = CASE WHEN excluded.last_seen >= dim_pupil.last_seen THEN excluded.full_name   ELSE dim_pupil.full_name   END,
                last_seen   = GREATEST(excluded.last_seen, dim_pupil.last_seen)
            """
        )
        con.execute(
            """
            DELETE FROM fact_pupil_snapshot
            WHERE date_key IN (SELECT DISTINCT CAST(strftime(snapshot_date, '%Y%m%d') AS INTEGER) FROM stg_clean)
            """
        )
        con.execute(
            """
            INSERT INTO fact_pupil_snapshot
            SELECT CAST(strftime(s.snapshot_date, '%Y%m%d') AS INTEGER),
                   s.pupil_id, a.academy_key, s.grade_id, s.status, s.stream, ?
            FROM stg_clean s
            JOIN dim_academy a ON a.academy_name = s.academy_name
            """,
            [run_id],
        )
        loaded = con.execute("SELECT COUNT(*) FROM fact_pupil_snapshot WHERE load_run_id = ?", [run_id]).fetchone()[0]
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.unregister("stg_clean")
        con.unregister("stg_grades")
    return int(loaded)


def save_audit(con: duckdb.DuckDBPyConnection, run_id: int, quality: list[dict], rejected: pd.DataFrame) -> None:
    if quality:
        dq = pd.DataFrame(quality)
        dq.insert(0, "run_id", run_id)
        con.register("stg_dq", dq)
        con.execute("INSERT INTO etl_data_quality SELECT run_id, rule, column_name, rows_affected, example FROM stg_dq")
        con.unregister("stg_dq")
    if len(rejected):
        rows = pd.DataFrame(
            {
                "run_id": run_id,
                "reason": rejected["reason"],
                "source_row": rejected["source_row"].astype(int),
                "raw_record": [
                    json.dumps({k: v for k, v in r.items() if k not in ("reason", "source_row")}, default=str)
                    for r in rejected.to_dict("records")
                ],
            }
        )
        con.register("stg_rej", rows)
        con.execute("INSERT INTO etl_rejected_row SELECT * FROM stg_rej")
        con.unregister("stg_rej")
