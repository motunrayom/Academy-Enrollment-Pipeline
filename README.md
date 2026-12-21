# Academy Enrollment Pipeline

A data pipeline for a network of primary schools. Every school day the school management system exports one row per pupil: who they are, their academy, grade and stream, and whether they are allowed in class (fees paid), withdrawn or graduated. The exports are messy. This project turns them into a clean, tested warehouse that can answer enrollment questions and feed a dashboard.

The schools and pupils are synthetic. A generator in this repo creates a full school year (February 2025 to February 2026, 33 academies, about 5,700 pupils, 920k rows) with realistic patterns, and with the kinds of mistakes real exports contain. Because the generator also records the true values, the tests can check that the pipeline recovers them.

## How the pieces fit

One Excel file feeds two loads that end in the same `StudentData` table. Power BI reads that table, from a CSV file today and from SQL Server once it is set up.

```mermaid
flowchart LR
    G[datagen] --> X[academy_snapshots_full_year.xlsx]
    X --> S[SSIS package] --> SQL[(SQL Server<br/>dbo.StudentData)]
    X --> P[Python pipeline] --> DW[(DuckDB<br/>StudentData view)]
    DW --> C[StudentData.csv]
    C -. today .-> BI[Power BI]
    SQL -. when ready .-> BI
```

| Route | Input | Output | Runs on |
|-------|-------|--------|---------|
| SSIS + T-SQL | the full-year Excel file | `dbo.StudentData` in SQL Server | Windows with SQL Server 2017+ |
| Python + DuckDB | the same Excel file (or the monthly CSVs) | `StudentData` view in `warehouse/students.duckdb`, and `data/StudentData.csv` | any machine |

Both routes apply the same cleaning, and `StudentData` has the same columns and types in both. A test checks the CSV's columns against `sql/sqlserver/01_setup.sql`. So the Power BI report switches from the CSV to SQL Server by changing one parameter: [docs/power_bi.md](docs/power_bi.md).

## What's in it

| Part | Stack | What it does |
|------|-------|--------------|
| `datagen/` | Python, NumPy | Generates monthly CSV exports and a truth file |
| `pipeline/` | Python, pandas, DuckDB | Extract → clean → star schema, with run logging and data-quality reporting |
| `sql/duckdb/` | SQL | Schema, reporting views, analysis queries |
| `sql/sqlserver/`, `ssis/` | T-SQL, SSIS | The same load on the Microsoft stack |
| `tests/` | pytest | Unit tests for each cleaning rule; end-to-end checks against the generator's truth |

## Architecture

```mermaid
flowchart LR
    G[datagen<br/>synthetic school year] --> X[monthly exports<br/>CSV]
    X --> E[extract<br/>read as text,<br/>check columns]
    E --> T[transform<br/>cleaning rules,<br/>reject bad rows]
    T --> W
    T -. counts per rule .-> Q[etl_data_quality]
    T -. unusable rows .-> R[etl_rejected_row]
    W --> V[reporting views] --> A[analysis queries]
    V --> D[dashboard]
    subgraph W[DuckDB warehouse]
        F[fact_pupil_snapshot]
        DA[dim_academy]
        DG[dim_grade]
        DD[dim_date]
        DP[dim_pupil]
    end
```

- **Grain:** one row per pupil per school day.
- **Loading:** one run per export file, replacing the snapshot dates the file contains. Re-loading a file changes nothing, and a new month extends the history. Each load is a single transaction.
- **Audit:** every run and step is written to `etl_run` and `etl_step_log`, outside the load transaction, so failed runs are recorded too.

## Quick start

```bash
pip install -e ".[dev]"
academy-generate --xlsx-all         # monthly CSVs + data/raw/exports/academy_snapshots_full_year.xlsx
academy-load --input data/raw/exports/academy_snapshots_full_year.xlsx --full-refresh
academy-export                      # data/StudentData.csv, for Power BI
pytest                              # 40 tests, about 15 seconds
```

`academy-load` reads the same Excel file as the SSIS package, in about a minute. Without `--input` it loads the monthly CSVs, which is faster. For the SSIS route, see [ssis/README.md](ssis/README.md).

The generator takes `--seed`, `--academies` and `--mean-pupils`. To run the analysis queries, use the [DuckDB command-line tool](https://duckdb.org/docs/installation/) (`duckdb warehouse/students.duckdb < sql/duckdb/analysis.sql`) or any DuckDB client.

## What the pipeline cleans

The full list, with row counts, is in [docs/data_quality.md](docs/data_quality.md).

- **Academy names:** `Dele-DE` and `Dele` are the same school. The code is split off and kept as an attribute.
- **Grades:** `Primary6` becomes `Primary 6`. Names come from a reference table keyed on grade ID, with a real teaching order (the source IDs run 16, 15, 1, 2…8).
- **Streams:** `a` becomes `A`.
- **Names:** stray punctuation, digits and spaces are removed and casing is fixed. IDs typed into name fields become NULL.
- **Duplicates and broken rows:** repeated pupil-days are dropped. Rows with no ID, no date or an unknown grade are rejected with a reason.
- **Business rules:** flagged, not changed. This covers `Graduated` pupils outside a final grade, possible duplicate registrations, missing export days, and academies that stop reporting.

## Reporting views

| View | Use |
|------|-----|
| `v_pupil_snapshot` | Flat table with every dimension joined in |
| `v_daily_enrollment` | Counts by day, academy, grade and status (no names) |
| `v_pupil_movement` | Day-over-day changes: joined, left, promoted, status or academy changed |
| `v_academy_reporting` | First and last export per academy; flags academies that stop |
| `v_possible_duplicate_registrations` | Two IDs with the same name in the same class on the same days |
| `v_missing_export_days` | School days with no export |
| `StudentData` | The same flat table as SQL Server's `dbo.StudentData`; exported to CSV for Power BI |

## Questions it answers

From `sql/duckdb/analysis.sql`. Dates and grade are variables at the top of the file.

- Pupils per academy on a given day, and the share sent home for unpaid fees
- How many school days each academy takes to get 80% of pupils back in class after term starts
- Joiners, leavers and transfers by month
- What happened to each grade at the year-end rollover: promoted, repeating, or not returned
- Which academies opened late or stopped reporting
- What the pipeline fixed or flagged, by rule

## Repository layout

```
datagen/             synthetic data generator (generate.py, names.py)
pipeline/            extract.py, transform.py, load.py, run.py, export.py
sql/duckdb/          schema.sql, views.sql, analysis.sql
sql/sqlserver/       00_eda.sql, 01_setup.sql (tables + procedure), 02_analysis.sql
ssis/                SSIS project for the SQL Server edition (see ssis/README.md)
data/reference/      grades.csv
data/raw/            generated exports and truth files (not committed)
docs/                data_quality.md, power_bi.md
tests/               test_transform.py, test_pipeline.py, test_generator.py, test_export.py
```

## Roadmap

- [x] Star schema, cleaning rules, run logging
- [x] Synthetic school year with known truth
- [x] SQL Server / SSIS edition
- [x] One Excel file for both routes; StudentData identical in SQL Server and DuckDB
- [ ] Power BI report on StudentData (CSV now, SQL Server later)
- [ ] Academy master data (region, opening date) as a second source
