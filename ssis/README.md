# SSIS edition

The same load built on SQL Server Integration Services. `AcademyEnrollment/AcademyEnrollment.sln` opens in Visual Studio with the SSIS Projects extension. The package is `StudentData.dtsx`.

## Control flow

1. **Truncate staging table.** Creates `dbo.tmp_studentData`, or empties it if it already exists.
2. **Load Data** (data flow):
   - Excel Source reads the file at the package parameter `ExcelFilePath`, sheet `Data`.
   - Character Map upper-cases `Stream`.
   - Data Conversion and Derived Column trim `PupilID`, `GradeId`, `Status` and `Stream`, and cut the code off `AcademyName` (`Dele-DE` → `Dele`).
   - The OLE DB destination writes to `dbo.tmp_studentData`. Rows that fail go to `dbo.badRow_StudentData`.
3. **Further Transformation.** Runs `EXEC prc_StudentData`, which cleans staging into `dbo.StudentData` and writes `dbo.process_log`.

A SQL Server log provider records package events.

## Running it

1. Generate an Excel copy of one month's export:
   `python -m datagen.generate --xlsx-month 2025-02`
   This writes `data/raw/exports/academy_snapshots_2025-02.xlsx`.
2. Run `sql/sqlserver/01_setup.sql`. It creates the `AcademyDW` database, the tables and the procedure.
3. Open the solution. Point the OLE DB connection manager at your server (it is set to `localhost`). Set `ExcelFilePath` to the file from step 1 (the default is `C:\data\academy_snapshots_2025-02.xlsx`).
4. Run the package, then `sql/sqlserver/00_eda.sql` (profiling) or `02_analysis.sql`.

The Excel source needs the Microsoft ACE OLE DB 12.0 provider, and its bitness has to match the debug run mode. Set `Run64BitRuntime` to False if only the 32-bit provider is installed.

## Differences from the Python edition

- **One file per run, full reload.** The procedure reloads `StudentData` completely; the Python edition replaces only the dates in each file.
- **Staging types.** `PupilID` and `GradeId` are staged as FLOAT because the package creates the table that way. The procedure converts them safely, but `NVARCHAR(50)` staging columns would be cleaner. That needs the data flow metadata refreshed in Visual Studio.
- **No academy code.** The package drops the code before staging, so this edition doesn't keep it.
- **Name casing.** Names keep the casing they were typed with.
- **Not yet run end to end.** The package and procedure haven't been run against the synthetic exports yet.
