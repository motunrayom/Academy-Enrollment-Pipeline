# SSIS edition

The same load built on SQL Server Integration Services. `AcademyEnrollment/AcademyEnrollment.sln` opens in Visual Studio with the SSIS Projects extension. The package is `StudentData.dtsx`.

## Control flow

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

1. Generate the whole year as one Excel file:
   `academy-generate --xlsx-all`
   This writes `data/raw/exports/academy_snapshots_full_year.xlsx` (917,747 rows, sheet `Data`, about 42 MB). Load this one file: the procedure empties `StudentData` on every run, so monthly files loaded one after another would keep only the last month.
2. Run `sql/sqlserver/01_setup.sql`. It creates the `AcademyDW` database, `StudentData`, `badRow_StudentData`, `process_log` and the procedure. The package creates `tmp_studentData` itself.
3. Open the solution. Point the OLE DB connection manager at your server (it is set to `localhost`). Copy the file from step 1 to `C:\data\academy_snapshots_full_year.xlsx`, or set the `ExcelFilePath` parameter to where it is.
4. Run the package, then `sql/sqlserver/00_eda.sql` (profiling) or `02_analysis.sql`.

The Excel source needs the Microsoft ACE OLE DB 12.0 provider, and its bitness has to match the debug run mode. Set `Run64BitRuntime` to False if only the 32-bit provider is installed.

## Tables

`StudentData` is the one data table, and the only one the dashboard reads. The other three are working tables: `tmp_studentData` (staging), `badRow_StudentData` (rows SSIS could not load) and `process_log` (one row per procedure run).

## Differences from the Python edition

- **One file per run, full reload.** The procedure reloads `StudentData` completely; the Python edition replaces only the dates in each file.
- **Staging types.** `PupilID` and `GradeId` are staged as FLOAT because the package creates the table that way. The procedure converts them safely, but `NVARCHAR(50)` staging columns would be cleaner. That needs the data flow metadata refreshed in Visual Studio.
- **No academy code.** The package drops the code before staging, so this edition doesn't keep it.
- **Name casing.** Names keep the casing they were typed with (`TIMOTHY`); the Python edition fixes it (`Timothy`). The dashboard doesn't show names, so this is the only difference in values.
- **Not yet run end to end.** The package and procedure haven't been run against the synthetic exports yet.
`StudentData` has the same columns, types and rows in both editions (see the DuckDB `StudentData` view).
