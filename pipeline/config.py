"""Paths and constants shared by the pipeline."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_INPUT = ROOT / "data" / "raw" / "exports"
DEFAULT_DB = ROOT / "warehouse" / "students.duckdb"
GRADES_CSV = ROOT / "data" / "reference" / "grades.csv"
SQL_DIR = ROOT / "sql" / "duckdb"

# Columns the source file must contain (case-insensitive match).
SOURCE_COLUMNS = [
    "SnapshotDate",
    "AcademyName",
    "PupilID",
    "FirstName",
    "MiddleName",
    "LastName",
    "Status",
    "GradeId",
    "GradeName",
    "Stream",
]

KNOWN_STATUSES = {
    "Allowed In Class",
    "Not Allowed In Class",
    "Withdrawn",
    "Graduated",
}

# Grades whose pupils can legitimately be "Graduated" (end of nursery, end of primary).
FINAL_GRADES = {"Top Class", "Primary 7"}
