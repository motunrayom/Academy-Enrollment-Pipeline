/* Analysis queries, SQL Server edition. Same questions as sql/duckdb/analysis.sql
   (the DuckDB file also covers fee-collection speed, movements and data quality).
   Change the variables, not the queries. */
USE AcademyDW;
GO

DECLARE @as_of_date    DATE        = '2025-10-15';
DECLARE @grade_id      INT         = 8;            -- Primary 7
DECLARE @year_end_date DATE        = '2025-12-05';
DECLARE @new_year_date DATE        = '2026-02-02';
DECLARE @month_start   DATE        = '2025-03-01';

-- 1. Enrolment by academy on a date, with the share sent home for unpaid fees
SELECT AcademyName,
       SUM(CASE WHEN Status <> 'Withdrawn' THEN 1 ELSE 0 END) AS pupils,
       CAST(100.0 * SUM(CASE WHEN Status = 'Not Allowed In Class' THEN 1 ELSE 0 END)
            / NULLIF(SUM(CASE WHEN Status <> 'Withdrawn' THEN 1 ELSE 0 END), 0) AS DECIMAL(5, 1)) AS pct_not_allowed
FROM dbo.StudentData
WHERE SnapshotDate = @as_of_date
GROUP BY AcademyName
ORDER BY pupils DESC;

-- 3. Status breakdown for one grade on a date
SELECT Status,
       COUNT(*) AS pupils,
       CAST(100.0 * COUNT(*) / SUM(COUNT(*)) OVER () AS DECIMAL(5, 1)) AS pct
FROM dbo.StudentData
WHERE GradeId = @grade_id AND SnapshotDate = @as_of_date
GROUP BY Status
ORDER BY pupils DESC;

-- 5. Year-end rollover by grade (grade order: Baby 1, Middle 2, Top 3, Primary 1-7 = 4-10)
WITH graded AS (
    SELECT PupilID, SnapshotDate, Status, GradeName,
           CASE GradeId WHEN 16 THEN 1 WHEN 15 THEN 2 WHEN 1 THEN 3 ELSE GradeId + 2 END AS GradeOrder
    FROM dbo.StudentData
)
SELECT b.GradeName AS grade_last_year,
       SUM(CASE WHEN a.GradeOrder = b.GradeOrder + 1 THEN 1 ELSE 0 END) AS promoted,
       SUM(CASE WHEN a.GradeOrder = b.GradeOrder     THEN 1 ELSE 0 END) AS repeating,
       SUM(CASE WHEN a.PupilID IS NULL               THEN 1 ELSE 0 END) AS not_returned
FROM graded b
LEFT JOIN graded a
       ON a.PupilID = b.PupilID AND a.SnapshotDate = @new_year_date
WHERE b.SnapshotDate = @year_end_date AND b.Status <> 'Withdrawn'
GROUP BY b.GradeName, b.GradeOrder
ORDER BY b.GradeOrder;

-- 6. Distinct pupils in a grade during a month
SELECT COUNT(DISTINCT PupilID) AS pupils
FROM dbo.StudentData
WHERE GradeId = @grade_id
  AND SnapshotDate >= @month_start
  AND SnapshotDate <  DATEADD(MONTH, 1, @month_start);

-- 7. Academies that opened late or stopped reporting
WITH reporting AS (
    SELECT AcademyName, MIN(SnapshotDate) AS first_snapshot, MAX(SnapshotDate) AS last_snapshot,
           COUNT(DISTINCT SnapshotDate) AS days_reported
    FROM dbo.StudentData
    GROUP BY AcademyName
)
SELECT *
FROM reporting
WHERE last_snapshot  < (SELECT MAX(SnapshotDate) FROM dbo.StudentData)
   OR first_snapshot > (SELECT MIN(SnapshotDate) FROM dbo.StudentData)
ORDER BY first_snapshot;
