-- Questions an operations team would ask of the warehouse.
-- Each one is driven by the variables below, so a new year of exports needs
-- no code changes.
--
-- Run with:  duckdb warehouse/students.duckdb < sql/duckdb/analysis.sql

SET VARIABLE as_of_date    = DATE '2025-10-15';
SET VARIABLE term_start    = DATE '2025-09-15';
SET VARIABLE grade_name    = 'Primary 7';
SET VARIABLE year_end_date = DATE '2025-12-05';   -- last school day of the year
SET VARIABLE new_year_date = DATE '2026-02-02';   -- first school day of the next year
SET VARIABLE month_start   = DATE '2025-03-01';

-- 1. Enrolment by academy on a date: pupils on the roll, and the share sent
--    home for unpaid fees.
SELECT academy_name,
       COUNT(*) FILTER (WHERE status <> 'Withdrawn')                    AS pupils,
       ROUND(100.0 * COUNT(*) FILTER (WHERE status = 'Not Allowed In Class')
             / COUNT(*) FILTER (WHERE status <> 'Withdrawn'), 1)        AS pct_not_allowed
FROM v_pupil_snapshot
WHERE snapshot_date = getvariable('as_of_date')
GROUP BY academy_name
ORDER BY pupils DESC;

-- 2. Fee collection speed: school days from the start of term until 80% of
--    each academy's pupils are allowed in class. Slowest first.
WITH daily AS (
    SELECT academy_name, snapshot_date,
           DENSE_RANK() OVER (ORDER BY snapshot_date) - 1 AS school_day,
           AVG(CASE WHEN status IN ('Allowed In Class', 'Graduated') THEN 1.0 ELSE 0 END) AS allowed_share
    FROM v_pupil_snapshot
    WHERE snapshot_date >= getvariable('term_start')
      AND snapshot_date <  getvariable('term_start') + INTERVAL 70 DAY
      AND status <> 'Withdrawn'
    GROUP BY academy_name, snapshot_date
)
SELECT academy_name,
       MIN(school_day) FILTER (WHERE allowed_share >= 0.8) AS school_days_to_80pct,
       ROUND(100 * MIN(allowed_share), 1)                  AS lowest_pct_allowed
FROM daily
GROUP BY academy_name
ORDER BY school_days_to_80pct DESC NULLS FIRST;

-- 3. Status breakdown for one grade on a date.
SELECT status,
       COUNT(*) AS pupils,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM v_pupil_snapshot
WHERE grade_name = getvariable('grade_name')
  AND snapshot_date = getvariable('as_of_date')
GROUP BY status
ORDER BY pupils DESC;

-- 4. Joiners and leavers by month (day-over-day movements).
SELECT date_trunc('month', snapshot_date)::DATE AS month,
       COUNT(*) FILTER (WHERE movement = 'joined')          AS joined,
       COUNT(*) FILTER (WHERE movement = 'left')            AS left_roll,
       COUNT(*) FILTER (WHERE movement = 'academy_changed') AS transferred
FROM v_pupil_movement
GROUP BY ALL
ORDER BY month;

-- 5. Year-end rollover: what happened to each grade between the last day of
--    one year and the first day of the next.
WITH before AS (
    SELECT pupil_id, grade_name, grade_order FROM v_pupil_snapshot
    WHERE snapshot_date = getvariable('year_end_date') AND status <> 'Withdrawn'
),
after AS (
    SELECT pupil_id, grade_order FROM v_pupil_snapshot
    WHERE snapshot_date = getvariable('new_year_date')
)
SELECT b.grade_name AS grade_last_year,
       COUNT(*) FILTER (WHERE a.grade_order = b.grade_order + 1) AS promoted,
       COUNT(*) FILTER (WHERE a.grade_order = b.grade_order)     AS repeating,
       COUNT(*) FILTER (WHERE a.pupil_id IS NULL)                AS not_returned
FROM before b
LEFT JOIN after a USING (pupil_id)
GROUP BY b.grade_name, b.grade_order
ORDER BY b.grade_order;

-- 6. Distinct pupils in a grade at any point in a month.
SELECT COUNT(DISTINCT pupil_id) AS pupils
FROM v_pupil_snapshot
WHERE grade_name = getvariable('grade_name')
  AND date_trunc('month', snapshot_date) = getvariable('month_start');

-- 7. Academies that opened late or stopped reporting.
SELECT academy_name, first_snapshot, last_snapshot, days_reported, stopped_reporting
FROM v_academy_reporting
WHERE stopped_reporting
   OR first_snapshot > (SELECT MIN(first_snapshot) FROM v_academy_reporting)
ORDER BY first_snapshot;

-- 8. Data quality across all loads: what the pipeline fixed or flagged.
SELECT rule, column_name, SUM(rows_affected)::BIGINT AS rows_affected
FROM etl_data_quality
WHERE run_id IN (SELECT MAX(run_id) FROM etl_run WHERE status = 'COMPLETED' GROUP BY source_file)
GROUP BY ALL
HAVING SUM(rows_affected) > 0
ORDER BY rows_affected DESC;
