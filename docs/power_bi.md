# Power BI on StudentData

The report reads one table, `StudentData`. Today it comes from `data/StudentData.csv`. Once SQL Server is set up, it comes from `dbo.StudentData`. Both have the same ten columns and types, so switching is one parameter change: the model, measures and visuals stay as they are.

| Column | Type | Example |
|---|---|---|
| SnapshotDate | Date | 2025-02-03 |
| AcademyName | Text | DELE |
| PupilID | Text | 798971554 |
| FirstName, MiddleName, LastName | Text | Zainab, (blank), Mugisha |
| Status | Text | Allowed In Class, Not Allowed In Class, Withdrawn, Graduated |
| GradeId | Whole number | 16, 15, 1, 2…8 |
| GradeName | Text | Baby Class … Primary 7 |
| Stream | Text | A |

## 1. Make the CSV

```bash
academy-generate --xlsx-all
academy-load --input data/raw/exports/academy_snapshots_full_year.xlsx --full-refresh
academy-export
```

This writes `data/StudentData.csv`: 917,603 rows, about 70 MB.

## 2. Parameters

In Power BI Desktop, **Transform data → Manage parameters → New**, four Text parameters:

| Name | Value now | Value later |
|---|---|---|
| `DataSource` | `CSV` | `SQL Server` |
| `CsvPath` | `C:\data\StudentData.csv` | (unused) |
| `SqlServer` | `localhost` | your server |
| `SqlDatabase` | `AcademyDW` | `AcademyDW` |

## 3. The StudentData query

**New source → Blank query**, name it `StudentData`, open **Advanced editor** and paste:

```
let
    FromCsv = Table.PromoteHeaders(
        Csv.Document(File.Contents(CsvPath), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
        [PromoteAllScalars = true]
    ),
    FromSql = Sql.Database(SqlServer, SqlDatabase){[Schema = "dbo", Item = "StudentData"]}[Data],
    Source = if DataSource = "SQL Server" then FromSql else FromCsv,
    Typed = Table.TransformColumnTypes(Source, {
        {"SnapshotDate", type date}, {"AcademyName", type text}, {"PupilID", type text},
        {"FirstName", type text}, {"MiddleName", type text}, {"LastName", type text},
        {"Status", type text}, {"GradeId", Int64.Type}, {"GradeName", type text}, {"Stream", type text}
    }),
    Blanks = Table.ReplaceValue(Typed, "", null, Replacer.ReplaceValue,
        {"FirstName", "MiddleName", "LastName", "Stream"})
in
    Blanks
```

Only the branch that `DataSource` picks is evaluated. The last step makes the CSV's empty cells NULL, as they are in SQL Server.

**To switch to SQL Server later:** set `DataSource` to `SQL Server`, enter your SQL Server credentials when Power BI asks, and press **Refresh**.

## 4. Grade order and school level

On `StudentData`, **New column**:

```
GradeOrder = SWITCH ( StudentData[GradeId], 16, 1, 15, 2, 1, 3, StudentData[GradeId] + 2 )

SchoolLevel = IF ( StudentData[GradeOrder] <= 3, "Pre-primary", "Primary" )
```

Then select `GradeName` → **Column tools → Sort by column → GradeOrder**.

## 5. Terms and calendar

**Home → Enter data**, a table named `Terms` (set `Start` and `End` to Date):

| Term | Start | End |
|---|---|---|
| 2025 T1 | 2025-02-03 | 2025-05-02 |
| 2025 T2 | 2025-05-26 | 2025-08-22 |
| 2025 T3 | 2025-09-15 | 2025-12-05 |
| 2026 T1 | 2026-02-02 | 2026-02-27 |

**Modeling → New table**:

```
Dates =
ADDCOLUMNS (
    DISTINCT ( SELECTCOLUMNS ( StudentData, "Date", StudentData[SnapshotDate] ) ),
    "Term", MAXX ( FILTER ( Terms, Terms[Start] <= [Date] && Terms[End] >= [Date] ), Terms[Term] ),
    "TermStart", MAXX ( FILTER ( Terms, Terms[Start] <= [Date] && Terms[End] >= [Date] ), Terms[Start] )
)
```

Relationship: `Dates[Date]` (one) → `StudentData[SnapshotDate]` (many). Use `Dates` columns in slicers and on axes.

## 6. Measures

Headcounts are snapshots: each is taken on the last day of the selection, never added across days.

```
Pupils On Roll =
VAR AsOf = MAX ( Dates[Date] )
RETURN
    CALCULATE ( COUNTROWS ( StudentData ), StudentData[Status] <> "Withdrawn", Dates[Date] = AsOf )

Pupils In Class =
VAR AsOf = MAX ( Dates[Date] )
RETURN
    CALCULATE (
        COUNTROWS ( StudentData ),
        StudentData[Status] IN { "Allowed In Class", "Graduated" },
        Dates[Date] = AsOf
    )

In-Class Rate = DIVIDE ( [Pupils In Class], [Pupils On Roll] )

On Roll At Term Start =
VAR TermStart = MAX ( Dates[TermStart] )
RETURN
    CALCULATE (
        COUNTROWS ( StudentData ),
        StudentData[Status] <> "Withdrawn",
        REMOVEFILTERS ( Dates ),
        Dates[Date] = TermStart
    )

Change Since Term Start = [Pupils On Roll] - [On Roll At Term Start]

Joiners On Day =
VAR D = MAX ( Dates[Date] )
VAR P = CALCULATE ( MAX ( Dates[Date] ), REMOVEFILTERS ( Dates ), Dates[Date] < D )
VAR Today = CALCULATETABLE ( VALUES ( StudentData[PupilID] ), REMOVEFILTERS ( Dates ), Dates[Date] = D )
VAR Before = CALCULATETABLE ( VALUES ( StudentData[PupilID] ), REMOVEFILTERS ( Dates ), Dates[Date] = P )
RETURN
    IF ( NOT ISBLANK ( P ), COUNTROWS ( EXCEPT ( Today, Before ) ) )

Leavers On Day =
VAR D = MAX ( Dates[Date] )
VAR P = CALCULATE ( MAX ( Dates[Date] ), REMOVEFILTERS ( Dates ), Dates[Date] < D )
VAR Today = CALCULATETABLE ( VALUES ( StudentData[PupilID] ), REMOVEFILTERS ( Dates ), Dates[Date] = D )
VAR Before = CALCULATETABLE ( VALUES ( StudentData[PupilID] ), REMOVEFILTERS ( Dates ), Dates[Date] = P )
RETURN
    IF ( NOT ISBLANK ( P ), COUNTROWS ( EXCEPT ( Before, Today ) ) )

Joiners This Term =
VAR AsOf = MAX ( Dates[Date] )
VAR TermStart = MAX ( Dates[TermStart] )
RETURN
    SUMX (
        FILTER ( ALL ( Dates[Date] ), Dates[Date] > TermStart && Dates[Date] <= AsOf ),
        CALCULATE ( [Joiners On Day] )
    )
```

With one academy selected, joiners and leavers include pupils transferring in and out of it.

## 7. Check the switch

With `Dates[Date]` set to 15 Oct 2025 and all academies, the CSV gives:

| Measure | Value |
|---|---|
| Pupils On Roll | 4,475 |
| Pupils In Class | 3,821 |
| In-Class Rate | 85.4% |
| On Roll At Term Start | 4,376 |
| Change Since Term Start | +99 |
| Joiners This Term | 151 |

After switching to SQL Server and refreshing, the same date should give the same values. If they match, the switch is complete. The only difference between the two sources is name casing, which no visual uses.
