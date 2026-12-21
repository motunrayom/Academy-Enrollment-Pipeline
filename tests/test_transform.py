import pytest

from pipeline.transform import clean_name, clean_snapshots, normalise_grade_name, split_academy

from .conftest import make_rows


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Grace Mary.", "Grace Mary"),
        (",paul", "Paul"),
        ("TUMUsiime.  Brian", "Tumusiime Brian"),
        ("Okello- Mukasa", "Okello-Mukasa"),
        ("o'neil", "O'Neil"),
        ("grace_mary", "Grace Mary"),
        ("521837466", None),
        (".", None),
        ("  ", None),
        (None, None),
    ],
)
def test_clean_name(raw, expected):
    assert clean_name(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Kalumba-KL", ("Kalumba", "KL")),
        ("Rima Central-RI", ("Rima Central", "RI")),
        ("Rima Central - ri", ("Rima Central", "RI")),
        ("Wabo Valley", ("Wabo Valley", None)),
        ("NDOGE ACADEMY", ("NDOGE ACADEMY", None)),
    ],
)
def test_split_academy(raw, expected):
    assert split_academy(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [("Primary1", "Primary 1"), ("Primary 7", "Primary 7"), (" top class ", "Top Class")],
)
def test_normalise_grade_name(raw, expected):
    assert normalise_grade_name(raw) == expected


def test_clean_snapshots_merges_academy_spellings(sample_rows, grades):
    result = clean_snapshots(make_rows(sample_rows), grades)
    academies = result.clean.drop_duplicates("academy_name").set_index("academy_name")["academy_code"].to_dict()
    assert academies == {"Kalumba": "KL", "Ndoge": "ND"}


def test_clean_snapshots_standardises_columns(sample_rows, grades):
    clean = clean_snapshots(make_rows(sample_rows), grades).clean
    assert set(clean["stream"]) == {"A", "B", "C"}
    assert set(clean["grade_name"]) == {"Primary 1", "Primary 2", "Primary 7", "Top Class", "Baby Class"}
    first = clean[(clean.pupil_id == "100000001")].iloc[0]
    assert (first.first_name, first.last_name) == ("Joseph", "Namata")
    assert clean.loc[clean.pupil_id == "100000003", "last_name"].isna().all()


def test_quality_report_counts(sample_rows, grades):
    quality = {(r["rule"], r["column_name"]): r["rows_affected"]
               for r in clean_snapshots(make_rows(sample_rows), grades).quality}
    assert quality[("academy_code_suffix_removed", "AcademyName")] == 4
    assert quality[("stream_uppercased", "Stream")] == 2
    assert quality[("grade_name_reformatted", "GradeName")] == 2
    assert quality[("name_symbols_removed", "LastName")] == 1  # the numeric last name


def test_unrepairable_rows_are_rejected(sample_rows, grades):
    rows = sample_rows + [
        ["not a date", "Ndoge", "100000009", "A", None, "B", "Allowed In Class", "2", "Primary 1", "A"],
        ["2025-02-04", "Ndoge", "ABC", "A", None, "B", "Allowed In Class", "2", "Primary 1", "A"],
        ["2025-02-04", "Ndoge", "100000010", "A", None, "B", "Allowed In Class", "99", "Primary 99", "A"],
    ]
    result = clean_snapshots(make_rows(rows), grades)
    assert len(result.clean) == len(sample_rows)
    assert sorted(result.rejected["reason"]) == ["invalid_pupil_id", "invalid_snapshot_date", "unknown_grade_id"]


def test_duplicate_pupil_day_is_dropped(sample_rows, grades):
    result = clean_snapshots(make_rows(sample_rows + [sample_rows[0]]), grades)
    assert len(result.clean) == len(sample_rows)
    dup = [r for r in result.quality if r["rule"] == "duplicate_pupil_snapshot_removed"][0]
    assert dup["rows_affected"] == 1


def test_graduated_outside_final_grade_is_counted(sample_rows, grades):
    rows = sample_rows + [
        ["2025-02-05", "Ndoge", "100000003", "Esther", None, "Kato", "Graduated", "2", "Primary 1", "A"],
        ["2025-02-05", "Ndoge", "100000004", "Ruth", None, "Apio", "Graduated", "1", "Top Class", "A"],
    ]
    quality = {r["rule"]: r["rows_affected"] for r in clean_snapshots(make_rows(rows), grades).quality}
    assert quality["graduated_outside_final_grade"] == 1
