import pandas as pd
import pytest

from pipeline.extract import read_grades

COLUMNS = ["SnapshotDate", "AcademyName", "PupilID", "FirstName", "MiddleName",
           "LastName", "Status", "GradeId", "GradeName", "Stream"]


def make_rows(rows):
    """Build a source-shaped frame of strings, as extract.read_source returns."""
    df = pd.DataFrame(rows, columns=COLUMNS).astype(object)
    return df.where(df.notna(), None)


@pytest.fixture
def grades():
    return read_grades()


@pytest.fixture
def sample_rows():
    """Two days, two academies (one written two ways), messy names, a promotion and a leaver."""
    return [
        # day 1
        ["2025-02-03", "Kalumba-KL", "100000001", "Joseph.", None, "NAMATA ", "Allowed In Class", "2", "Primary1", "a"],
        ["2025-02-03", "Kalumba-KL", "100000002", ",paul", ".", "Okello", "Not Allowed In Class", "8", "Primary 7", "A"],
        ["2025-02-03", "Ndoge", "100000003", "Esther", None, "521837466", "Allowed In Class", "1", "Top Class", "b"],
        # day 2: same academy without the code, pupil 1 promoted, pupil 2 gone, new pupil 4
        ["2025-02-04", "Kalumba", "100000001", "Joseph", None, "Namata", "Allowed In Class", "3", "Primary2", "A"],
        ["2025-02-04", "Ndoge-ND", "100000003", "Esther", None, None, "Withdrawn", "1", "Top Class", "B"],
        ["2025-02-04", "Ndoge-ND", "100000004", "Okello- Mukasa", None, "Kato", "Allowed In Class", "16", "Baby Class", "C"],
    ]


@pytest.fixture
def sample_file(tmp_path, sample_rows):
    path = tmp_path / "snapshots.csv"
    pd.DataFrame(sample_rows, columns=COLUMNS).to_csv(path, index=False)
    return path
