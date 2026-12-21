"""Cleaning rules for the pupil snapshot file.

Every rule is a small function so it can be unit tested, and every rule
reports how many rows it touched. That report becomes the data-quality
table in the warehouse, so the dashboard can show what the pipeline fixed.

Rows that cannot be repaired (no pupil ID, no date, unknown grade) are
rejected rather than guessed, and kept with the reason for review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from .config import FINAL_GRADES, KNOWN_STATUSES

# Letters (any alphabet), spaces, apostrophes and hyphens are allowed in names.
_NAME_DISALLOWED = re.compile(r"[^\w\s'\-]|[\d_]")
_ACADEMY_SUFFIX = re.compile(r"^(?P<name>.+?)\s*-\s*(?P<code>[A-Za-z]{2})$")


@dataclass
class CleanResult:
    clean: pd.DataFrame
    rejected: pd.DataFrame
    quality: list[dict] = field(default_factory=list)


class _QualityLog:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, rule: str, column: str, mask: pd.Series, before: pd.Series | None = None) -> None:
        n = int(mask.sum())
        example = None
        if n and before is not None:
            example = str(before[mask].iloc[0])
        self.rows.append({"rule": rule, "column_name": column, "rows_affected": n, "example": example})


# --------------------------------------------------------------------------- #
# Single-column rules
# --------------------------------------------------------------------------- #
def clean_name(value: object) -> object:
    """Strip digits and symbols from a name part, collapse spaces, fix casing.

    'Grace Mary.' -> 'Grace Mary', ',paul' -> 'Paul',
    'TUMUsiime.  Brian' -> 'Tumusiime Brian', '521837466' -> None.
    """
    if value is None or pd.isna(value):
        return None
    text = _NAME_DISALLOWED.sub(" ", str(value))
    text = re.sub(r"\s*-\s*", "-", text)          # 'Okello- Mukasa' -> 'Okello-Mukasa'
    text = re.sub(r"\s+", " ", text).strip(" -'")
    if not text:
        return None
    return re.sub(r"[^\s'\-]+", lambda m: m.group(0)[:1].upper() + m.group(0)[1:].lower(), text)


def split_academy(value: object) -> tuple[str | None, str | None]:
    """'Dele-DE' -> ('Dele', 'DE'); 'Dele' -> ('Dele', None)."""
    if value is None or pd.isna(value):
        return None, None
    text = re.sub(r"\s+", " ", str(value)).strip()
    match = _ACADEMY_SUFFIX.match(text)
    if match:
        return match.group("name").strip(), match.group("code").upper()
    return text, None


def normalise_grade_name(value: object) -> object:
    """'Primary1' -> 'Primary 1', '  top class ' -> 'Top Class'."""
    if value is None or pd.isna(value):
        return None
    text = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    return text.title()


# --------------------------------------------------------------------------- #
# Whole-frame cleaning
# --------------------------------------------------------------------------- #
def clean_snapshots(raw: pd.DataFrame, grades: pd.DataFrame) -> CleanResult:
    """Apply every cleaning rule to the raw extract.

    ``raw`` must have the source columns as strings (see extract.read_source).
    ``grades`` is the reference table from data/reference/grades.csv.
    """
    q = _QualityLog()
    df = raw.copy()
    df["source_row"] = range(2, len(df) + 2)  # spreadsheet row number, header is row 1

    # Trim every text column first; count values that had stray whitespace.
    for col in ["AcademyName", "FirstName", "MiddleName", "LastName", "Status", "GradeName", "Stream", "PupilID", "GradeId"]:
        s = df[col]
        stripped = s.str.strip()
        q.add("trim_whitespace", col, s.notna() & (s != stripped), s)
        df[col] = stripped.replace("", None)

    # --- Rejections: rows we cannot trust ------------------------------------
    reasons = pd.Series(None, index=df.index, dtype="object")

    snapshot = pd.to_datetime(df["SnapshotDate"], errors="coerce").dt.normalize()
    reasons[snapshot.isna()] = "invalid_snapshot_date"

    pupil = df["PupilID"].str.replace(r"\.0$", "", regex=True)
    bad_pupil = ~pupil.fillna("").str.fullmatch(r"\d+")
    reasons[reasons.isna() & bad_pupil] = "invalid_pupil_id"

    grade_id = pd.to_numeric(df["GradeId"], errors="coerce").astype("Int64")
    known_grade = grade_id.isin(grades["grade_id"])
    reasons[reasons.isna() & ~known_grade] = "unknown_grade_id"

    academy_parts = df["AcademyName"].map(split_academy)
    academy = academy_parts.str[0]
    reasons[reasons.isna() & academy.isna()] = "missing_academy"

    df["SnapshotDate"] = snapshot
    df["PupilID"] = pupil
    df["GradeId"] = grade_id
    df["academy_name"] = academy
    df["academy_code"] = academy_parts.str[1]

    rejected_mask = reasons.notna()
    rejected = raw.loc[rejected_mask].copy()
    rejected.insert(0, "reason", reasons[rejected_mask])
    rejected.insert(1, "source_row", df.loc[rejected_mask, "source_row"])
    for reason, count in reasons[rejected_mask].value_counts().items():
        q.rows.append({"rule": f"reject_{reason}", "column_name": None, "rows_affected": int(count), "example": None})
    df = df.loc[~rejected_mask].copy()

    # --- One row per pupil per snapshot ---------------------------------------------
    dup = df.duplicated(subset=["PupilID", "SnapshotDate"], keep="first")
    q.add("duplicate_pupil_snapshot_removed", "PupilID", dup, df["PupilID"])
    df = df.loc[~dup]

    # --- Academy: one canonical spelling per academy --------------------------
    q.add("academy_code_suffix_removed", "AcademyName", df["academy_code"].notna(), df["AcademyName"])
    # Same academy can be written in different cases on different days; keep the
    # most frequent spelling and record the 2-letter code wherever it appears.
    key = df["academy_name"].str.upper()
    canonical = df.groupby(key)["academy_name"].agg(lambda s: s.value_counts().index[0])
    codes = df.dropna(subset=["academy_code"]).groupby(key.loc[df["academy_code"].notna()])["academy_code"].agg(
        lambda s: s.value_counts().index[0]
    )
    df["academy_name"] = key.map(canonical)
    df["academy_code"] = key.map(codes)

    # --- Names -----------------------------------------------------------------
    for col in ["FirstName", "MiddleName", "LastName"]:
        before = df[col]
        after = before.map(clean_name)
        # Report symbol/digit removal separately from simple re-casing.
        stripped = before.map(lambda v: None if v is None or pd.isna(v) else re.sub(r"\s+", " ", str(v)).strip())
        symbols = before.notna() & (stripped.str.lower() != after.str.lower())
        recased = before.notna() & ~symbols & (stripped != after)
        q.add("name_symbols_removed", col, symbols, before)
        q.add("name_recased", col, recased, before)
        df[col] = after
    q.add("missing_value", "LastName", df["LastName"].isna())

    # --- Grade: canonical name comes from the reference table ----------------
    canonical_grade = df["GradeId"].map(grades.set_index("grade_id")["grade_name"])
    raw_grade = df["GradeName"].map(normalise_grade_name)
    q.add("grade_name_reformatted", "GradeName", df["GradeName"].notna() & (df["GradeName"] != raw_grade), df["GradeName"])
    q.add("grade_name_mismatch_with_id", "GradeName", raw_grade.notna() & (raw_grade != canonical_grade), df["GradeName"])
    df["GradeName"] = canonical_grade

    # --- Stream ------------------------------------------------------------------
    stream = df["Stream"].str.upper()
    q.add("stream_uppercased", "Stream", df["Stream"].notna() & (df["Stream"] != stream), df["Stream"])
    invalid_stream = stream.notna() & ~stream.str.fullmatch(r"[A-Z]")
    q.add("stream_invalid", "Stream", invalid_stream, df["Stream"])
    df["Stream"] = stream.mask(invalid_stream)

    # --- Status --------------------------------------------------------------------
    unknown_status = ~df["Status"].isin(KNOWN_STATUSES)
    q.add("status_unknown", "Status", unknown_status, df["Status"])
    # Business rule: only pupils finishing nursery or primary can be "Graduated".
    # Kept as-is (it is what the source says) but counted, so it shows up in reporting.
    stale = (df["Status"] == "Graduated") & ~df["GradeName"].isin(FINAL_GRADES)
    q.add("graduated_outside_final_grade", "Status", stale, df["PupilID"])

    clean = pd.DataFrame(
        {
            "snapshot_date": df["SnapshotDate"].dt.date,
            "pupil_id": df["PupilID"],
            "academy_name": df["academy_name"],
            "academy_code": df["academy_code"],
            "first_name": df["FirstName"],
            "middle_name": df["MiddleName"],
            "last_name": df["LastName"],
            "status": df["Status"],
            "grade_id": df["GradeId"].astype(int),
            "grade_name": df["GradeName"],
            "stream": df["Stream"],
            "source_row": df["source_row"],
        }
    ).reset_index(drop=True)

    return CleanResult(clean=clean, rejected=rejected.reset_index(drop=True), quality=q.rows)
