"""Run the pipeline end to end.

    python -m pipeline.run                                  # every export in data/raw/exports/
    python -m pipeline.run --input path/to/export.csv       # one file (CSV or Excel)
    python -m pipeline.run --input some/folder --full-refresh

A folder is loaded file by file in name order, one run per file, the way
monthly exports would arrive.

Every run and every step is written to etl_run / etl_step_log. Logging
happens outside the load transaction, so a failed run is still recorded.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import extract, load, transform
from .config import DEFAULT_DB, DEFAULT_INPUT, GRADES_CSV

log = logging.getLogger("pipeline")


class _Steps:
    def __init__(self, con, run_id: int):
        self.con, self.run_id, self.n = con, run_id, 0

    @contextmanager
    def step(self, name: str):
        self.n += 1
        started, t0 = datetime.now(), time.perf_counter()
        holder = {"rows": None}
        log.info("step %d: %s", self.n, name)
        try:
            yield holder
        except Exception as exc:
            self._write(name, "FAILED", holder["rows"], started, t0, str(exc))
            raise
        self._write(name, "COMPLETED", holder["rows"], started, t0, None)

    def _write(self, name, status, rows, started, t0, message):
        self.con.execute(
            "INSERT INTO etl_step_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [self.run_id, self.n, name, status, rows, started, datetime.now(), round(time.perf_counter() - t0, 3), message],
        )


def run(input_path: str | Path = DEFAULT_INPUT, db_path: str | Path = DEFAULT_DB,
        grades_path: str | Path = GRADES_CSV, full_refresh: bool = False) -> dict:
    input_path = Path(input_path)
    con = load.connect(db_path)
    if full_refresh:
        con.execute("DELETE FROM fact_pupil_snapshot; DELETE FROM dim_pupil; DELETE FROM dim_academy; DELETE FROM dim_date;")

    run_id = con.execute("SELECT nextval('seq_run_id')").fetchone()[0]
    started, t0 = datetime.now(), time.perf_counter()
    con.execute(
        "INSERT INTO etl_run (run_id, source_file, started_at, status) VALUES (?, ?, ?, 'STARTED')",
        [run_id, input_path.name, started],
    )
    steps = _Steps(con, run_id)
    summary = {"run_id": run_id, "source_file": input_path.name}
    try:
        with steps.step("extract") as s:
            raw = extract.read_source(input_path)
            grades = extract.read_grades(grades_path)
            s["rows"] = len(raw)
            con.execute("UPDATE etl_run SET source_sha256 = ?, rows_read = ? WHERE run_id = ?",
                        [extract.file_sha256(input_path), len(raw), run_id])

        with steps.step("transform") as s:
            result = transform.clean_snapshots(raw, grades)
            s["rows"] = len(result.clean)
            load.save_audit(con, run_id, result.quality, result.rejected)

        with steps.step("load") as s:
            if result.clean.empty:
                raise ValueError("No valid rows to load")
            loaded = load.load_snapshots(con, result.clean, grades, run_id)
            s["rows"] = loaded

        with steps.step("refresh_views"):
            load.create_views(con)

        summary.update(
            status="COMPLETED", rows_read=len(raw), rows_loaded=loaded, rows_rejected=len(result.rejected),
            snapshot_from=result.clean["snapshot_date"].min(), snapshot_to=result.clean["snapshot_date"].max(),
        )
        con.execute(
            """UPDATE etl_run SET status = 'COMPLETED', ended_at = ?, duration_s = ?, rows_loaded = ?,
                   rows_rejected = ?, snapshot_from = ?, snapshot_to = ?, message = 'SUCCESS'
               WHERE run_id = ?""",
            [datetime.now(), round(time.perf_counter() - t0, 3), loaded, len(result.rejected),
             summary["snapshot_from"], summary["snapshot_to"], run_id],
        )
    except Exception as exc:
        con.execute(
            "UPDATE etl_run SET status = 'FAILED', ended_at = ?, duration_s = ?, message = ? WHERE run_id = ?",
            [datetime.now(), round(time.perf_counter() - t0, 3), str(exc)[:2000], run_id],
        )
        summary.update(status="FAILED", message=str(exc))
        raise
    finally:
        con.close()
    return summary


def input_files(path: str | Path) -> list[Path]:
    path = Path(path)
    if path.is_dir():
        files = sorted(p for p in path.iterdir()
                       if p.suffix.lower() in {".csv", ".xlsx"} and not p.name.startswith(("~$", ".")))
        # If a month exists as both CSV and Excel, load it once.
        seen, unique = set(), []
        for f in files:
            if f.stem not in seen:
                seen.add(f.stem)
                unique.append(f)
        if not unique:
            raise extract.SourceError(f"No .csv or .xlsx files in {path}")
        return unique
    return [path]


def run_many(path: str | Path = DEFAULT_INPUT, db_path: str | Path = DEFAULT_DB,
             grades_path: str | Path = GRADES_CSV, full_refresh: bool = False) -> list[dict]:
    summaries = []
    for i, f in enumerate(input_files(path)):
        summaries.append(run(f, db_path, grades_path, full_refresh=full_refresh and i == 0))
        s = summaries[-1]
        log.info("run %s %s: %s read, %s loaded, %s rejected", s["run_id"], f.name,
                 s["rows_read"], s["rows_loaded"], s["rows_rejected"])
    return summaries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load pupil snapshots into the DuckDB warehouse.")
    parser.add_argument("--input", default=DEFAULT_INPUT, help="CSV/Excel export, or a folder of them")
    parser.add_argument("--db", default=DEFAULT_DB, help="DuckDB file to load into")
    parser.add_argument("--grades", default=GRADES_CSV, help="Grade reference CSV")
    parser.add_argument("--full-refresh", action="store_true", help="Empty the warehouse before loading")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        summaries = run_many(args.input, args.db, args.grades, args.full_refresh)
    except Exception as exc:  # already logged to etl_run
        log.error("Run failed: %s", exc)
        return 1
    log.info("Done: %d file(s), %s rows loaded, %s rejected",
             len(summaries), sum(s["rows_loaded"] for s in summaries),
             sum(s["rows_rejected"] for s in summaries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
