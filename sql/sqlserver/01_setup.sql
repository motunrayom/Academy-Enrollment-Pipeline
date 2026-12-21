/* =============================================================================
   SQL Server edition: database objects used by the SSIS package
   (ssis/AcademyEnrollment/AcademyEnrollment/StudentData.dtsx).

   Flow:  export (.xlsx) --SSIS--> dbo.tmp_studentData (staging, recreated by the package)
                         --EXEC prc_StudentData--> dbo.StudentData (clean)

   Design notes
   - PupilID: the package stages it as FLOAT. An implicit FLOAT -> VARCHAR
     conversion turns 512345678 into '5.12346e+008' and merges different
     pupils, so it is converted through BIGINT.
   - Grade names come from ref_grade, keyed on GradeId, so 'Primary1' and
     'Primary 1' can't drift apart.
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

/* ---------------------------------------------------------------- reference */
IF OBJECT_ID('dbo.ref_grade') IS NOT NULL DROP TABLE dbo.ref_grade;
GO
CREATE TABLE dbo.ref_grade (
    GradeId      INT          NOT NULL PRIMARY KEY,
    GradeName    VARCHAR(50)  NOT NULL,
    GradeOrder   INT          NOT NULL,
    SchoolLevel  VARCHAR(20)  NOT NULL
);
INSERT INTO dbo.ref_grade (GradeId, GradeName, GradeOrder, SchoolLevel) VALUES
    (16, 'Baby Class',   1, 'Pre-primary'),
    (15, 'Middle Class', 2, 'Pre-primary'),
    ( 1, 'Top Class',    3, 'Pre-primary'),
    ( 2, 'Primary 1',    4, 'Primary'),
    ( 3, 'Primary 2',    5, 'Primary'),
    ( 4, 'Primary 3',    6, 'Primary'),
    ( 5, 'Primary 4',    7, 'Primary'),
    ( 6, 'Primary 5',    8, 'Primary'),
    ( 7, 'Primary 6',    9, 'Primary'),
    ( 8, 'Primary 7',   10, 'Primary');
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
        FROM dbo.tmp_studentData s
        JOIN dbo.ref_grade g ON g.GradeId = CAST(s.GradeId AS INT)
        WHERE s.SnapshotDate IS NOT NULL
          AND s.PupilID IS NOT NULL;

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
