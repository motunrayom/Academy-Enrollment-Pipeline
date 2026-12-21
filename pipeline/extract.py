"""Read the source file (Excel or CSV) into a frame of strings."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from .config import GRADES_CSV, SOURCE_COLUMNS


class SourceError(ValueError):
    """The input file is missing or does not have the expected shape."""


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_source(path: str | Path, sheet: str | int = 0) -> pd.DataFrame:
    """Load the snapshot file with every column as text.

    Reading as text keeps IDs and names exactly as typed (no float PupilIDs,
    no numbers silently turned into names); typing happens in transform.
    Column names are matched case-insensitively so a re-exported file with
    'pupilid' still loads.
    """
    path = Path(path)
    if not path.exists():
        raise SourceError(f"Input file not found: {path}")

    if path.suffix.lower() in {".xlsx", ".xlsm", ".xls"}:
        df = pd.read_excel(path, sheet_name=sheet, dtype=str)
    elif path.suffix.lower() == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    else:
        raise SourceError(f"Unsupported file type: {path.suffix}")

    lookup = {str(c).strip().lower(): c for c in df.columns}
    missing = [c for c in SOURCE_COLUMNS if c.lower() not in lookup]
    if missing:
        raise SourceError(f"Input file is missing columns: {', '.join(missing)}")

    df = df[[lookup[c.lower()] for c in SOURCE_COLUMNS]]
    df.columns = SOURCE_COLUMNS
    # pandas reads Excel dates as 'YYYY-MM-DD HH:MM:SS' strings with dtype=str; fine for to_datetime.
    return df.astype(object).where(df.notna(), None)


def read_grades(path: str | Path = GRADES_CSV) -> pd.DataFrame:
    grades = pd.read_csv(path)
    grades["grade_id"] = grades["grade_id"].astype(int)
    return grades
