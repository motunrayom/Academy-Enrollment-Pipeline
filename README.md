# Academy Enrollment Pipeline

This project takes daily student enrollment exports from multiple schools, cleans the data, and prepares it for reporting and analysis. This project demonstrates an end-to-end data engineering and analytics solution, covering data integration, extraction, transformation, warehousing and reporting.

The idea behind this project is: school administrators need reliable information about student enrollment, attendance eligibility, transfers, withdrawals and academic progression. However, the data coming from operational systems is not always ready for analysis.

To address this, the project simulates a real-world school enrollment environment and builds a pipeline to clean, validate and transform daily exports into a structured data warehouse, with a Power BI dashboard providing insights into enrollment trends and academy performance.

The project uses synthetic data representing a network of 33 academies. It covers a full academic year, from February 2025 to February 2026, with approximately 917,747 records covering 5,664 pupils.

# Project Overview

The pipeline provides two implementations for processing the same source data:

1. Python and DuckDB: A Python-based ETL pipeline that cleans the data and loads it into a dimensional warehouse.

2. SQL Server and SSIS: An alternative implementation using SQL Server Integration Services and stored procedures.

Both approaches are designed to produce a reporting table called StudentData, which can be used as the source for Power BI reporting.

## Project Composition

| Part | Stack | What it does |
|------|-------|--------------|
| `datagen/` | Python, NumPy | Generates monthly CSV exports and a truth file |
| `pipeline/` | Python, pandas, DuckDB | Extract → clean → star schema, with run logging and data-quality reporting |
| `sql/duckdb/` | SQL | Schema, reporting views, analysis queries |
| `sql/sqlserver/`, `ssis/` | T-SQL, SSIS | The same load on the Microsoft stack |
| `tests/` | pytest | Unit tests for each cleaning rule; end-to-end checks against the generator's truth |

## Technology Stack

| Area | Technology |
|------|-------|--------------|
| Programming | Python |
| Data processing | Numpy, pandas |
| Data warehouse | DuckDB, SQL Server |
| Data modelling | STAR Schema |
| Reporting | Power BI |
| ETL | Python, SQL, SSIS |
| Testing | Pytest |
| Source control | Git, GitHub |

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

## What the pipeline does

# 1. Data Generation

Rather than relying on actual student records, the project includes a data generator that creates synthetic school enrollment data.

The generated dataset contains:
- **33 academies.
- **Approximately 5,664 pupils.
- **208 school days.
- **Approximately 917,747 pupil-day records.
- **Student enrollment and academic progression information.
- **Deliberately introduced data inconsistencies to simulate real-world source-system challenges.

The generator also maintains a separate file containing the original expected values. This makes it possible to validate whether the transformation logic is producing the expected results.

# 2. Data Extraction and Cleaning

The Python pipeline extracts data from Excel and CSV files, validates the source structure and applies a series of transformation rules.

Some of the issues handled include:

- **Inconsistent academy names, such as Dele-DE and Dele.

- **Inconsistent grade formats, such as Primary6 and Primary 6.

- **Inconsistent student name casing and formatting.

- **Lowercase and invalid stream values.

- **Duplicate student records for the same school day.

- **Missing student IDs and snapshot dates.

- **Invalid grade references.

Records that cannot be reliably processed are rejected with corresponding reasons. Other data-quality issues are flagged for investigation rather than automatically corrected.

This distinction is important because not every unusual record is necessarily incorrect.

# 3. Data Modelling and Warehousing

The cleaned data is loaded into a DuckDB warehouse using a star schema.

The main tables include:

| Table | Description |
|------|-----|
| `fact_pupil_snapshot` | Daily student enrollment snapshots. |
| `dim_pupil` | Student identification and descriptive information. |
| `dim_academy` | Academy information. |
| `dim_grade` | Grade information and academic ordering. |
| `dim_date` | Calendar attributes for reporting. |

The grain of the fact table is one record per pupil per school day.

This structure supports historical analysis of enrollment, student movements and changes in academic status.

# 4. ETL Logging and Data Quality Monitoring

The pipeline also includes logging and audit mechanisms to make processing easier to monitor and troubleshoot.

The audit tables include:

- **etl_run:** Records each pipeline execution, including its status, duration and source file.
- **etl_step_log:** Tracks individual ETL steps and their execution status.
- **etl_data_quality:** Records data-quality rules and the number of affected records.
- **etl_rejected_row:** Stores rejected records and the reasons they were rejected.

The loading process also uses database transactions to prevent partially completed loads from being committed.

For the Python implementation, loading the same export again replaces the affected snapshot dates rather than creating duplicate records. New dates can be added without replacing the entire historical dataset.

# 5. Reporting and Analysis

The warehouse includes reporting views designed to simplify downstream analysis.

Some of the available views are:

| View | Use |
|------|-----|
| `v_pupil_snapshot` | Combines student and dimensional attributes into a flat reporting view. |
| `v_daily_enrollment` | Provides enrollment counts by academy, grade, date and status. |
| `v_pupil_movement` | Identifies daily changes, including joiners, leavers and transfers. |
| `v_academy_reporting` | Tracks academy reporting activity and identifies academies that stop submitting data. |
| `v_possible_duplicate_registrations` | Highlights potentially duplicated student registrations. |
| `v_missing_export_days` | Identifies school days with missing exports. |

These views provide a foundation for analysing enrollment trends and monitoring school performance.

## Sample Business Questions

The resulting dataset can be used to answer the following business questions. SQL queries addressing each question are available in `sql/duckdb/analysis.sql`.

- How many pupils are enrolled in each academy?
- What percentage of enrolled pupils are allowed into class?
- Which academies have the highest number of pupils sent home due to unpaid fees?
- How many new pupils join or leave an academy each month?
- How long does it take academies to reach 80% enrollment participation after a new term begins?
- Which academies have stopped submitting their daily enrollment records?
- How many pupils have progressed to the next grade, repeated a grade or failed to return?

# Getting Started

# 1. Clone the repository

```
git clone https://github.com/motunrayom/Academy-Enrollment-Pipeline.git

cd Academy-Enrollment-Pipeline

```

# 2. Install dependencies

```
pip install -e ".[dev]"
```

# 3. Generate the synthetic dataset

To generate the full academic year as monthly CSV files and a consolidated Excel file:

```
academy-generate --xlsx-all
```

The generated files will be available under in `data/raw/exports/`
# 4. Run the Python ETL pipeline

To load the consolidated Excel file:

```
academy-load --input data/raw/exports/academy_snapshots_full_year.xlsx --full-refresh

```
The pipeline will extract, clean and load the data into the DuckDB warehouse.

Alternatively, you can load the monthly CSV files directly by running:

```
academy-load --full-refresh

```

# 5. Run the tests

```

pytest

```
The tests cover individual transformation rules, pipeline execution and validation against the synthetic data generator's expected values.

# Running the SQL Server / SSIS Implementation

The repository also includes an SSIS implementation for users who want to explore the Microsoft data engineering stack.

To get started:

1. Generate the consolidated Excel dataset using academy-generate --xlsx-all.
2. Execute sql/sqlserver/01_setup.sql to create the database, tables and stored procedure.
3. Open ssis/AcademyEnrollment/AcademyEnrollment.sln in Visual Studio with the SSIS Projects extension installed.
4. Configure the SQL Server connection and Excel file path.
5. Execute the StudentData.dtsx package.

The SSIS implementation uses a full reload rather than the date-based incremental replacement used by the Python implementation.

See ssis/README.md for the detailed setup instructions and current limitations.

# Power BI Reporting

To demonstrate how the processed data can support actual business decisions, A Power BI dashboard was developed using the output of the enrollment pipeline.

The dashboard provides an overview of student enrollment across the academies, with insights into enrollment trends, student movements, attendance eligibility and academy-level performance.

## Dashboard Preview

### 1. Enrollment Overview

![Overview page: ](images/enrollment_overview.png)

### 2. Academy lookup

![academy_lookup: ](images/academy_lookup.png)

See docs/power_bi.md for the setup instructions and DAX measures.

# Testing and Data Quality

Data quality is a major part of this project.

The pipeline does not simply remove every record that looks unusual. It distinguishes between formatting issues that can be corrected safely, records that cannot be processed, and business-rule exceptions that require further investigation.

The data quality documentation includes the identified issues, affected record counts and the actions taken.

See `docs/data_quality.md` for the full breakdown.

## Repository layout

```
datagen/             synthetic data generator (generate.py, names.py)
pipeline/            extract.py, transform.py, load.py, run.py, export.py
sql/duckdb/          schema.sql, views.sql, analysis.sql
sql/sqlserver/       00_eda.sql, 01_setup.sql, 02_analysis.sql
ssis/                SSIS project for the SQL Server edition (see ssis/README.md)
data/reference/      grades.csv
data/raw/            generated exports and truth files (not committed)
docs/                data_quality.md, power_bi.md
tests/               Automated tests (test_transform.py, test_pipeline.py, test_generator.py)
```

*This project uses entirely synthetic data. No real student or academy records are included.*
