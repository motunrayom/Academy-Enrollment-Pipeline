/* Profiling queries for a new export, run against the staging table after the
   SSIS package has loaded it (before prc_StudentData). These are the checks
   that led to the cleaning rules; docs/data_quality.md has the findings. */
USE AcademyDW;
GO

-- Volume and coverage
SELECT COUNT(*) AS total_rows,
       COUNT(DISTINCT PupilID) AS pupils,
       COUNT(DISTINCT SnapshotDate) AS snapshot_dates,
       MIN(SnapshotDate) AS first_date,
       MAX(SnapshotDate) AS last_date
FROM dbo.tmp_studentData;

-- Exact duplicate rows
SELECT COUNT(*) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM dbo.tmp_studentData) d) AS duplicate_rows
FROM dbo.tmp_studentData;

-- More than one row for a pupil on a day
SELECT PupilID, SnapshotDate, COUNT(*) AS n
FROM dbo.tmp_studentData
GROUP BY PupilID, SnapshotDate
HAVING COUNT(*) > 1;

-- Missing keys
SELECT SUM(CASE WHEN PupilID IS NULL THEN 1 ELSE 0 END)      AS no_pupil_id,
       SUM(CASE WHEN SnapshotDate IS NULL THEN 1 ELSE 0 END) AS no_date,
       SUM(CASE WHEN GradeId IS NULL THEN 1 ELSE 0 END)      AS no_grade,
       SUM(CASE WHEN LastName IS NULL THEN 1 ELSE 0 END)     AS no_last_name
FROM dbo.tmp_studentData;

-- Value sets: statuses, streams (case), grades (name vs ID)
SELECT Status, COUNT(*) AS n FROM dbo.tmp_studentData GROUP BY Status ORDER BY n DESC;
SELECT Stream COLLATE Latin1_General_CS_AS AS stream, COUNT(*) AS n
FROM dbo.tmp_studentData GROUP BY Stream COLLATE Latin1_General_CS_AS ORDER BY stream;
SELECT CAST(GradeId AS INT) AS grade_id, GradeName, COUNT(*) AS n
FROM dbo.tmp_studentData GROUP BY CAST(GradeId AS INT), GradeName ORDER BY grade_id, GradeName;

-- Grade IDs the procedure doesn't know (it skips those rows)
SELECT DISTINCT CAST(GradeId AS INT) AS grade_id
FROM dbo.tmp_studentData
WHERE CAST(GradeId AS INT) NOT IN (16, 15, 1, 2, 3, 4, 5, 6, 7, 8) OR GradeId IS NULL;

-- Academy spellings: the same academy with and without a code suffix.
-- (The SSIS package strips the suffix on the way in, so check the source file
-- directly if this returns nothing.)
SELECT LEFT(AcademyName, CHARINDEX('-', AcademyName + '-') - 1) AS academy,
       COUNT(DISTINCT AcademyName) AS spellings
FROM dbo.tmp_studentData
GROUP BY LEFT(AcademyName, CHARINDEX('-', AcademyName + '-') - 1)
HAVING COUNT(DISTINCT AcademyName) > 1;

-- Names with digits or symbols
SELECT TOP 50 FirstName, MiddleName, LastName
FROM dbo.tmp_studentData
WHERE FirstName  LIKE '%[^A-Za-z ''-]%'
   OR MiddleName LIKE '%[^A-Za-z ''-]%'
   OR LastName   LIKE '%[^A-Za-z ''-]%';

-- Last snapshot per academy: finds academies that stop reporting
SELECT AcademyName, MAX(SnapshotDate) AS last_snapshot
FROM dbo.tmp_studentData
GROUP BY AcademyName
HAVING MAX(SnapshotDate) < (SELECT MAX(SnapshotDate) FROM dbo.tmp_studentData)
ORDER BY last_snapshot;

-- Same full name, same academy, different IDs: possible duplicate registrations
SELECT AcademyName, CONCAT_WS(' ', FirstName, MiddleName, LastName) AS full_name,
       COUNT(DISTINCT PupilID) AS ids
FROM dbo.tmp_studentData
GROUP BY AcademyName, CONCAT_WS(' ', FirstName, MiddleName, LastName)
HAVING COUNT(DISTINCT PupilID) > 1
ORDER BY ids DESC;
