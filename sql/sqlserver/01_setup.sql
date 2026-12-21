/* =============================================================================
   SQL Server edition: database objects used by the SSIS package
   (ssis/AcademyEnrollment/AcademyEnrollment/StudentData.dtsx).

      Flow:  full-year export (.xlsx) --SSIS--> dbo.tmp_studentData (staging, made by the package)
                                   --EXEC prc_StudentData--> dbo.StudentData (clean)

   StudentData is the one data table: the dashboard reads only it. The others
   are working tables: staging and badRow_StudentData for SSIS, process_log
   for the procedure's run history.

   Needs SQL Server 2017 or later (TRIM, TRANSLATE).

   Design notes
   - PupilID: the package stages it as FLOAT. An implicit FLOAT -> VARCHAR
     conversion turns 512345678 into '5.12346e+008' and merges different
     pupils, so it is converted through BIGINT.
   - Rows with no date or no pupil ID are skipped, and a pupil repeated on the
     same day is loaded once (StudentData's key is SnapshotDate + PupilID).
   - Grade names come from the GradeId, through a fixed list in the procedure,
     so 'Primary1' and 'Primary 1' can't drift apart. Rows with a GradeId not
     in the list are skipped.
   - The academy code suffix ('Kalumba-KL') is stripped here as well as in the
     package, so the procedure also works if staging is loaded another way.
   - Names: digits and symbols removed, repeated spaces collapsed, empty -> NULL.
     Hyphens and apostrophes are kept.
   - Logging: the STARTED row is written before the transaction and the
     FAILED row after the rollback, so failed runs stay in process_log.

   Matches the cleaning rules in pipeline/transform.py, except name casing,
   which this edition leaves as typed.
   ============================================================================= */

IF DB_ID('AcademyDW') IS NULL
    CREATE DATABASE AcademyDW;
GO
USE AcademyDW;
GO

/* ---------------------------------------------------------------- clean table */
IF OBJECT_ID('dbo.StudentData') IS NOT NULL DROP TABLE dbo.StudentData;
GO
CREATE TABLE dbo.StudentData (
    SnapshotDate  DATE          NOT NULL,
    AcademyName   VARCHAR(255)  NOT NULL,
    PupilID       VARCHAR(50)   NOT NULL,
    FirstName     VARCHAR(255)  NULL,
    MiddleName    VARCHAR(255)  NULL,
    LastName      VARCHAR(255)  NULL,
    Status        VARCHAR(50)   NOT NULL,
    GradeId       INT           NOT NULL,
    GradeName     VARCHAR(50)   NOT NULL,
    Stream        VARCHAR(5)    NULL,
    CONSTRAINT PK_StudentData PRIMARY KEY (SnapshotDate, PupilID)
);
GO

/* ---------------------------------------------------------------- SSIS error rows */
-- The package's "Load rows with error" output writes here; it does not create it.
IF OBJECT_ID('dbo.badRow_StudentData') IS NULL
CREATE TABLE dbo.badRow_StudentData (
    SnapshotDate            DATETIME       NULL,
    AcademyName             NVARCHAR(255)  NULL,
    FirstName               NVARCHAR(255)  NULL,
    MiddleName              NVARCHAR(255)  NULL,
    LastName                NVARCHAR(255)  NULL,
    Status                  NVARCHAR(255)  NULL,
    GradeName               NVARCHAR(255)  NULL,
    Stream                  NVARCHAR(255)  NULL,
    ErrorCode               INT            NULL,
    ErrorColumn             INT            NULL,
    [Excel Source.PupilID]  FLOAT          NULL,
    [Excel Source.GradeId]  FLOAT          NULL
);
GO


/* ---------------------------------------------------------------- process log */
IF OBJECT_ID('dbo.process_log') IS NOT NULL DROP TABLE dbo.process_log;
GO
CREATE TABLE dbo.process_log (
    process_sequence  INT           NOT NULL PRIMARY KEY,
    process_type      VARCHAR(225),
    process_name      VARCHAR(225),
    max_date          DATE,
    status            VARCHAR(50),
    message           VARCHAR(5000),
    row_count         INT,
    start_date        DATETIME,
    end_date          DATETIME,
    duration          INT
);
GO

IF OBJECT_ID('dbo.SEQ_STUDENTData') IS NOT NULL DROP SEQUENCE dbo.SEQ_STUDENTData;
GO
CREATE SEQUENCE dbo.SEQ_STUDENTData START WITH 1 INCREMENT BY 1;
GO

/* ---------------------------------------------------------------- name cleaner */
-- Removes digits and symbols, collapses repeated spaces, returns NULL if nothing is left.
CREATE OR ALTER FUNCTION dbo.fn_clean_name (@name NVARCHAR(255))
RETURNS NVARCHAR(255)
AS
BEGIN
    DECLARE @x NVARCHAR(255) =
        TRANSLATE(@name, '1234567890!@#$%^&*()"_.,;:/\?+=[]{}<>|~`',
                         '                                        ');
    -- collapse any run of spaces to one
    SET @x = REPLACE(REPLACE(REPLACE(@x, ' ', '<>'), '><', ''), '<>', ' ');
    SET @x = REPLACE(REPLACE(@x, ' -', '-'), '- ', '-');
    RETURN NULLIF(TRIM(@x), '');
END;
GO

/* ---------------------------------------------------------------- load procedure */
CREATE OR ALTER PROCEDURE dbo.prc_StudentData
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    DECLARE @seq_val        BIGINT   = NEXT VALUE FOR dbo.SEQ_STUDENTData;
    DECLARE @start_date     DATETIME = GETDATE();
    DECLARE @rows_processed INT;
    DECLARE @max_date       DATE;

    -- Logged outside the transaction so it survives a rollback.
    INSERT INTO dbo.process_log (process_sequence, process_type, process_name, status, row_count, start_date)
    VALUES (@seq_val, 'PROCEDURE', 'prc_StudentData', 'STARTED', 0, @start_date);

    BEGIN TRY
        BEGIN TRANSACTION;

        TRUNCATE TABLE dbo.StudentData;

        INSERT INTO dbo.StudentData
            (SnapshotDate, AcademyName, PupilID, FirstName, MiddleName, LastName,
             Status, GradeId, GradeName, Stream)
        SELECT
            CAST(s.SnapshotDate AS DATE),
            UPPER(TRIM(CASE WHEN TRIM(s.AcademyName) LIKE '%-[A-Za-z][A-Za-z]'
                            THEN LEFT(TRIM(s.AcademyName), LEN(TRIM(s.AcademyName)) - 3)
                            ELSE s.AcademyName END)),
            CONVERT(VARCHAR(50), CONVERT(BIGINT, s.PupilID)),
            dbo.fn_clean_name(s.FirstName),
            dbo.fn_clean_name(s.MiddleName),
            dbo.fn_clean_name(s.LastName),
            TRIM(s.Status),
            g.GradeId,
            g.GradeName,
            NULLIF(UPPER(TRIM(s.Stream)), '')
                FROM (
            -- One row per pupil per day: the export sometimes repeats rows.
            SELECT *, ROW_NUMBER() OVER (PARTITION BY CAST(SnapshotDate AS DATE), PupilID
                                         ORDER BY (SELECT NULL)) AS rn
            FROM dbo.tmp_studentData
            WHERE SnapshotDate IS NOT NULL
              AND PupilID IS NOT NULL
        ) s
        JOIN (VALUES
            (16, 'Baby Class'), (15, 'Middle Class'), (1, 'Top Class'),
            (2, 'Primary 1'), (3, 'Primary 2'), (4, 'Primary 3'), (5, 'Primary 4'),
            (6, 'Primary 5'), (7, 'Primary 6'), (8, 'Primary 7')
        ) AS g (GradeId, GradeName) ON g.GradeId = CAST(s.GradeId AS INT)
        WHERE s.rn = 1;

        SET @rows_processed = @@ROWCOUNT;
        SELECT @max_date = MAX(SnapshotDate) FROM dbo.StudentData;

        COMMIT TRANSACTION;

        UPDATE dbo.process_log
        SET status    = 'COMPLETED',
            message   = 'SUCCESS',
            row_count = @rows_processed,
            max_date  = @max_date,
            end_date  = GETDATE(),
            duration  = DATEDIFF(SECOND, @start_date, GETDATE())
        WHERE process_sequence = @seq_val;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;

        UPDATE dbo.process_log
        SET status   = 'FAILED',
            message  = ERROR_MESSAGE(),
            end_date = GETDATE(),
            duration = DATEDIFF(SECOND, @start_date, GETDATE())
        WHERE process_sequence = @seq_val;

        THROW;
    END CATCH;
END;
GO

-- EXEC dbo.prc_StudentData;   -- called by the SSIS package's "Further Transformation" task
