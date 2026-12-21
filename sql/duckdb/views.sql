-- Reporting views. Recreated after every load, so they always match the schema.

-- One flat row per pupil per snapshot: the easiest thing to point a BI tool at.
CREATE OR REPLACE VIEW v_pupil_snapshot AS
SELECT
    d.full_date      AS snapshot_date,
    f.pupil_id,
    p.full_name,
    a.academy_name,
    a.academy_code,
    g.grade_name,
    g.grade_order,
    g.school_level,
    f.status,
    f.stream
FROM fact_pupil_snapshot f
JOIN dim_date    d ON d.date_key    = f.date_key
JOIN dim_pupil   p ON p.pupil_id    = f.pupil_id
JOIN dim_academy a ON a.academy_key = f.academy_key
JOIN dim_grade   g ON g.grade_key   = f.grade_key;

-- Pupil counts by day, academy, grade and status (no names: safe to share).
CREATE OR REPLACE VIEW v_daily_enrollment AS
SELECT
    d.full_date AS snapshot_date,
    a.academy_name,
    g.grade_name,
    g.grade_order,
    g.school_level,
    f.status,
    COUNT(*) AS pupils
FROM fact_pupil_snapshot f
JOIN dim_date    d ON d.date_key    = f.date_key
JOIN dim_academy a ON a.academy_key = f.academy_key
JOIN dim_grade   g ON g.grade_key   = f.grade_key
GROUP BY ALL;

-- Day-over-day movements. Each snapshot date is compared with the previous
-- snapshot date in the data (not the previous calendar day), so gaps are fine.
CREATE OR REPLACE VIEW v_pupil_movement AS
WITH snapshot_dates AS (
    SELECT date_key, LAG(date_key) OVER (ORDER BY date_key) AS prev_date_key
    FROM (SELECT DISTINCT date_key FROM fact_pupil_snapshot)
),
cur AS (
    SELECT s.date_key, s.prev_date_key, f.pupil_id, f.academy_key, f.grade_key, f.status
    FROM snapshot_dates s
    JOIN fact_pupil_snapshot f ON f.date_key = s.date_key
    WHERE s.prev_date_key IS NOT NULL
),
prev AS (
    SELECT s.date_key, s.prev_date_key, f.pupil_id, f.academy_key, f.grade_key, f.status
    FROM snapshot_dates s
    JOIN fact_pupil_snapshot f ON f.date_key = s.prev_date_key
),
paired AS (
    SELECT
        COALESCE(c.date_key, p.date_key)           AS date_key,
        COALESCE(c.prev_date_key, p.prev_date_key) AS prev_date_key,
        COALESCE(c.pupil_id, p.pupil_id)           AS pupil_id,
        p.academy_key AS prev_academy_key, c.academy_key AS academy_key,
        p.grade_key   AS prev_grade_key,   c.grade_key   AS grade_key,
        p.status      AS prev_status,      c.status      AS status
    FROM cur c
    FULL OUTER JOIN prev p
      ON p.date_key = c.date_key AND p.pupil_id = c.pupil_id
),
movements AS (
    SELECT *, 'joined' AS movement FROM paired WHERE prev_academy_key IS NULL
    UNION ALL
    SELECT *, 'left' FROM paired WHERE academy_key IS NULL
    UNION ALL
    SELECT *, 'grade_changed' FROM paired
     WHERE academy_key IS NOT NULL AND prev_academy_key IS NOT NULL AND grade_key <> prev_grade_key
    UNION ALL
    SELECT *, 'status_changed' FROM paired
     WHERE academy_key IS NOT NULL AND prev_academy_key IS NOT NULL AND status <> prev_status
    UNION ALL
    SELECT *, 'academy_changed' FROM paired
     WHERE academy_key IS NOT NULL AND prev_academy_key IS NOT NULL AND academy_key <> prev_academy_key
)
SELECT
    d.full_date  AS snapshot_date,
    pd.full_date AS previous_snapshot_date,
    m.pupil_id,
    m.movement,
    COALESCE(a.academy_name, pa.academy_name) AS academy_name,
    pg.grade_name AS from_grade,
    g.grade_name  AS to_grade,
    CASE WHEN m.movement = 'grade_changed'
         THEN (CASE WHEN g.grade_order > pg.grade_order THEN 'promoted' ELSE 'moved down' END)
    END AS grade_direction,
    m.prev_status AS from_status,
    m.status      AS to_status
FROM movements m
JOIN dim_date d  ON d.date_key  = m.date_key
JOIN dim_date pd ON pd.date_key = m.prev_date_key
LEFT JOIN dim_academy a  ON a.academy_key  = m.academy_key
LEFT JOIN dim_academy pa ON pa.academy_key = m.prev_academy_key
LEFT JOIN dim_grade   g  ON g.grade_key    = m.grade_key
LEFT JOIN dim_grade   pg ON pg.grade_key   = m.prev_grade_key;

-- Which academies report on which days. Flags academies that stop reporting
-- before the latest snapshot (closed, or exports stopped).
CREATE OR REPLACE VIEW v_academy_reporting AS
WITH bounds AS (
    SELECT MIN(date_key) AS min_key, MAX(date_key) AS max_key, COUNT(DISTINCT date_key) AS snapshot_days
    FROM fact_pupil_snapshot
)
SELECT
    a.academy_name,
    a.academy_code,
    MIN(d.full_date)            AS first_snapshot,
    MAX(d.full_date)            AS last_snapshot,
    COUNT(DISTINCT f.date_key)  AS days_reported,
    b.snapshot_days - COUNT(DISTINCT f.date_key) AS days_missing,
    MAX(f.date_key) < b.max_key AS stopped_reporting
FROM fact_pupil_snapshot f
JOIN dim_academy a ON a.academy_key = f.academy_key
JOIN dim_date d    ON d.date_key    = f.date_key
CROSS JOIN bounds b
GROUP BY a.academy_name, a.academy_code, b.snapshot_days, b.max_key;

-- Possible duplicate registrations: two pupil IDs with the same full name,
-- in the same academy and grade on the same days. Not merged automatically:
-- children can share a name. shared_days helps judge: a duplicate usually
-- disappears after a few weeks, when someone cleans it up.
CREATE OR REPLACE VIEW v_possible_duplicate_registrations AS
SELECT
    a.academy_name,
    p1.full_name,
    f1.pupil_id AS pupil_id_1,
    f2.pupil_id AS pupil_id_2,
    COUNT(*)              AS shared_days,
    MIN(d.full_date)      AS first_shared_date,
    MAX(d.full_date)      AS last_shared_date
FROM fact_pupil_snapshot f1
JOIN fact_pupil_snapshot f2
  ON f2.date_key = f1.date_key AND f2.academy_key = f1.academy_key
 AND f2.grade_key = f1.grade_key AND f2.pupil_id > f1.pupil_id
JOIN dim_pupil p1  ON p1.pupil_id = f1.pupil_id
JOIN dim_pupil p2  ON p2.pupil_id = f2.pupil_id
JOIN dim_academy a ON a.academy_key = f1.academy_key
JOIN dim_date d    ON d.date_key = f1.date_key
WHERE p1.full_name IS NOT NULL AND p1.full_name = p2.full_name
GROUP BY a.academy_name, p1.full_name, f1.pupil_id, f2.pupil_id;

-- Weekdays with no export between two snapshot dates less than two weeks apart
-- (longer gaps are school holidays). Usually an outage in the source system.
CREATE OR REPLACE VIEW v_missing_export_days AS
WITH snapshot_dates AS (
    SELECT full_date, LEAD(full_date) OVER (ORDER BY full_date) AS next_date
    FROM dim_date
    WHERE date_key IN (SELECT DISTINCT date_key FROM fact_pupil_snapshot)
)
SELECT CAST(gap.d AS DATE) AS missing_date, dayname(gap.d) AS day_name
FROM snapshot_dates s,
     generate_series(s.full_date + INTERVAL 1 DAY, s.next_date - INTERVAL 1 DAY, INTERVAL 1 DAY) AS gap(d)
WHERE s.next_date IS NOT NULL
  AND s.next_date - s.full_date < 14
  AND isodow(gap.d) <= 5;


-- The same table SQL Server holds (dbo.StudentData, sql/sqlserver/01_setup.sql):
-- one flat row per pupil per school day, with the same column names, types and
-- cleaning (academy names upper-cased, code removed). A report built on its CSV
-- export can switch to SQL Server without changes.
CREATE OR REPLACE VIEW StudentData AS
SELECT
    d.full_date           AS SnapshotDate,
    UPPER(a.academy_name) AS AcademyName,
    f.pupil_id            AS PupilID,
    p.first_name          AS FirstName,
    p.middle_name         AS MiddleName,
    p.last_name           AS LastName,
    f.status              AS Status,
    f.grade_key           AS GradeId,
    g.grade_name          AS GradeName,
    f.stream              AS Stream
FROM fact_pupil_snapshot f
JOIN dim_date    d ON d.date_key    = f.date_key
JOIN dim_academy a ON a.academy_key = f.academy_key
JOIN dim_grade   g ON g.grade_key   = f.grade_key
JOIN dim_pupil   p ON p.pupil_id    = f.pupil_id;
