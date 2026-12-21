# Data quality

The exports come from the school management system, one row per pupil per school day, and they are messy in the ways real exports usually are. This page lists what goes wrong, what the pipeline does about it, and the questions it leaves open.

The figures are from the default generated year (`python -m datagen.generate`, seed 2025): 917,747 rows, 5,664 pupils, 33 academies, 208 school days. Every run records the same counts in `etl_data_quality` and the rows it couldn't use in `etl_rejected_row`, so this page can be checked against any load.

## Formatting problems: fixed

| Problem | Example | Rows | Handling |
|---------|---------|------|----------|
| Academy name sometimes carries a 2-letter code, sometimes not | `Dele-DE` / `Dele` | 458,331 | Code split into `dim_academy.academy_code`; one academy, one name |
| Stream written in lower case | `a` | 324,124 | Upper-cased; anything that isn't a single letter becomes NULL |
| Grade name without a space | `Primary6` | 180,765 | Name taken from `data/reference/grades.csv` by grade ID |
| Name in the wrong case | `TIMOTHY`, `brenda` | ~109,000 | Each word capitalised |
| Stray spaces around names | `" Peter"` | ~108,000 | Trimmed, repeated spaces collapsed |
| Punctuation or digits in names | `,opio`, `Grace.`, `grace_mary` | ~91,000 | Removed; hyphens and apostrophes kept |
| Placeholder or ID typed in a name field | middle name `.`, surname `521837466` | part of the above | Becomes NULL |

## Rows that can't be trusted: rejected or dropped

| Problem | Rows | Handling |
|---------|------|----------|
| Same pupil exported twice for one day | 132 | Duplicate dropped (`duplicate_pupil_snapshot_removed`) |
| No pupil ID | 7 | Rejected with reason, kept in `etl_rejected_row` |
| Grade ID that doesn't exist | 4 | Rejected |
| No snapshot date | 1 | Rejected |

## Business-rule checks: flagged, not changed

These rows are valid as data but don't make sense. The pipeline keeps them exactly as the source says and reports them, because fixing them would mean guessing.

| Check | Finding | Where to look |
|-------|---------|---------------|
| `Graduated` outside a final grade (Top Class, Primary 7) | 155 rows: pupils promoted to Primary 1 still marked `Graduated` in their first week | `etl_data_quality`, rule `graduated_outside_final_grade` |
| Same name, same academy and grade, two IDs, on the same days | 27 pairs. 26 overlap for 3–9 weeks and then one ID disappears, which looks like a duplicate registration being cleaned up. One pair shares the whole year and is probably two different children | `v_possible_duplicate_registrations` |
| Weekdays with no export between two school days | 2 days (6 Oct 2025, 25 Feb 2026) | `v_missing_export_days` |
| Academy stops appearing | Baki, last export 22 Aug 2025 | `v_academy_reporting` |

## Structural quirks worth knowing

- **Grade IDs are not in teaching order.** 16 = Baby Class, 15 = Middle Class, 1 = Top Class, 2–8 = Primary 1–7. Use `dim_grade.grade_order` to sort.
- **Withdrawn pupils stay in the export for a few days** with status `Withdrawn`, then disappear. A pupil "leaving" in `v_pupil_movement` is the day they drop out of the export, not the day they were withdrawn.
- **Year-end rollover.** On the first day of the new school year everyone moves up a grade (a few repeat), Primary 7 leaves and a new Baby Class arrives. Comparisons across that date measure the rollover, not dropouts.
- **Fees drive daily status.** About 19% of pupil-days are `Not Allowed In Class`. Close to half the pupils are sent home on the first day of each term. The share falls as fees come in, then rises again mid-term, when second instalments fall due.

## Open questions

Things I would take to the people who run the system:

1. Why does the export add the academy code on some days and not others? Is it two export jobs?
2. Should `Graduated` reset when a pupil is promoted, or does it mean something after promotion?
3. Who cleans up duplicate registrations, and could the system warn at registration instead?
4. Is there a record of export outages, so missing days can be told apart from academies that didn't report?
5. Are names needed downstream at all? If not, the warehouse can drop them at load and hold no personal data.
