-- Star schema for daily pupil snapshots (DuckDB edition).
-- Safe to run repeatedly: every object is created only if missing.

-- ---------------------------------------------------------------- dimensions
CREATE SEQUENCE IF NOT EXISTS seq_academy_key START 1;

CREATE TABLE IF NOT EXISTS dim_academy (
    academy_key   INTEGER PRIMARY KEY,
    academy_name  VARCHAR NOT NULL UNIQUE,   -- code suffix removed: 'Dele'
    academy_code  VARCHAR                    -- 2-letter code from 'Dele-DE', when known
);

CREATE TABLE IF NOT EXISTS dim_grade (
    grade_key     INTEGER PRIMARY KEY,       -- source GradeId
    grade_name    VARCHAR NOT NULL,
    grade_order   INTEGER NOT NULL,          -- Baby Class = 1 ... Primary 7 = 10
    school_level  VARCHAR NOT NULL           -- Pre-primary / Primary
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key      INTEGER PRIMARY KEY,       -- yyyymmdd
    full_date     DATE NOT NULL UNIQUE,
    day_name      VARCHAR,
    iso_week      INTEGER,
    month_name    VARCHAR,
    year          INTEGER,
    is_weekend    BOOLEAN
);

CREATE TABLE IF NOT EXISTS dim_pupil (
    pupil_id      VARCHAR PRIMARY KEY,
    first_name    VARCHAR,
    middle_name   VARCHAR,
    last_name     VARCHAR,
    full_name     VARCHAR,
    last_seen     DATE                        -- names are taken from the latest snapshot
);

-- ---------------------------------------------------------------- fact
-- Grain: one pupil on one snapshot date.
CREATE TABLE IF NOT EXISTS fact_pupil_snapshot (
    date_key      INTEGER NOT NULL REFERENCES dim_date (date_key),
    pupil_id      VARCHAR NOT NULL REFERENCES dim_pupil (pupil_id),
    academy_key   INTEGER NOT NULL REFERENCES dim_academy (academy_key),
    grade_key     INTEGER NOT NULL REFERENCES dim_grade (grade_key),
    status        VARCHAR NOT NULL,
    stream        VARCHAR,
    load_run_id   INTEGER NOT NULL,
    PRIMARY KEY (date_key, pupil_id)
);

-- ---------------------------------------------------------------- ETL audit
CREATE SEQUENCE IF NOT EXISTS seq_run_id START 1;

CREATE TABLE IF NOT EXISTS etl_run (
    run_id         INTEGER PRIMARY KEY,
    source_file    VARCHAR,
    source_sha256  VARCHAR,
    started_at     TIMESTAMP,
    ended_at       TIMESTAMP,
    duration_s     DOUBLE,
    status         VARCHAR,                  -- STARTED / COMPLETED / FAILED
    rows_read      INTEGER,
    rows_loaded    INTEGER,
    rows_rejected  INTEGER,
    snapshot_from  DATE,
    snapshot_to    DATE,
    message        VARCHAR
);

CREATE TABLE IF NOT EXISTS etl_step_log (
    run_id      INTEGER,
    step_no     INTEGER,
    step        VARCHAR,
    status      VARCHAR,
    row_count   INTEGER,
    started_at  TIMESTAMP,
    ended_at    TIMESTAMP,
    duration_s  DOUBLE,
    message     VARCHAR
);

CREATE TABLE IF NOT EXISTS etl_data_quality (
    run_id         INTEGER,
    rule           VARCHAR,
    column_name    VARCHAR,
    rows_affected  INTEGER,
    example        VARCHAR
);

CREATE TABLE IF NOT EXISTS etl_rejected_row (
    run_id      INTEGER,
    reason      VARCHAR,
    source_row  INTEGER,
    raw_record  VARCHAR                      -- the original row as JSON
);
