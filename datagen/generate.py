"""Generate a school year of daily pupil snapshots for a network of academies.

    python -m datagen.generate                      # default: 32 academies, Feb 2025 - Feb 2026
    python -m datagen.generate --academies 8 --seed 7 --out /tmp/exports
    python -m datagen.generate --xlsx-month 2025-02 # also write that month as .xlsx (for SSIS)
    python -m datagen.generate --xlsx-all           # also write the whole year as one .xlsx (for SSIS)

Output: one CSV per month in data/raw/exports/, laid out like an export from a
school management system (one row per pupil per school day). A manifest with
the true values sits next to it in data/raw/_truth/, so tests can check that
the pipeline recovers what was put in.

What the data models
--------------------
- Three terms plus the first month of the next school year, weekdays only.
- Fees: at the start of each term most pupils are "Not Allowed In Class" until
  their fees are paid. Payment speed varies by academy. Some pupils never pay
  and are more likely to withdraw.
- Joiners in the first weeks of each term, withdrawals during the year
  (shown as "Withdrawn" for a few days, then gone from the export), transfers
  between academies, one academy closing after term 2 and one opening in term 2.
- "Graduated": Primary 7 after their leaving exams, Top Class (last nursery
  year) after their graduation in late November.
- New-year rollover: everyone moves up a grade, Primary 7 leaves, a new Baby
  Class arrives.

What the export gets wrong (on purpose)
---------------------------------------
- Academy name sometimes carries a 2-letter code suffix ("Kalumba-KL").
- Stream sometimes lower case, grade name sometimes "Primary1".
- Typos in names: stray punctuation and spaces, wrong casing, underscores,
  a pupil number typed into the surname field, missing surnames.
- The same child registered twice with two IDs, until someone cleans it up.
- A few rows exported twice, a few rows with no ID, no date or a grade code
  that does not exist, and two school days with no export at all.
- Some promoted Top Class pupils keep the "Graduated" status for their first
  week in Primary 1.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .names import FIRST_NAMES, ONSETS, PLACE_SUFFIXES, SURNAMES, VOWELS

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "raw" / "exports"
DEFAULT_TRUTH = ROOT / "data" / "raw" / "_truth"

COLUMNS = ["SnapshotDate", "AcademyName", "PupilID", "FirstName", "MiddleName",
           "LastName", "Status", "GradeId", "GradeName", "Stream"]

# Grades in teaching order; the source system's IDs are not in that order.
GRADES = [
    (16, "Baby Class"), (15, "Middle Class"), (1, "Top Class"),
    (2, "Primary 1"), (3, "Primary 2"), (4, "Primary 3"), (5, "Primary 4"),
    (6, "Primary 5"), (7, "Primary 6"), (8, "Primary 7"),
]
TOP_CLASS, PRIMARY_7 = 2, 9          # positions in GRADES
STREAM_SIZE = 40                     # pupils per stream before a new one opens

ALLOWED, NOT_ALLOWED, WITHDRAWN, GRADUATED = (
    "Allowed In Class", "Not Allowed In Class", "Withdrawn", "Graduated")


@dataclass
class Config:
    seed: int = 2025
    academies: int = 32
    mean_pupils: int = 130
    terms: tuple = (
        (date(2025, 2, 3), date(2025, 5, 2)),
        (date(2025, 5, 26), date(2025, 8, 22)),
        (date(2025, 9, 15), date(2025, 12, 5)),
        (date(2026, 2, 2), date(2026, 2, 27)),   # first month of the next year: shows the rollover
    )
    p7_exams_end: date = date(2025, 11, 6)
    top_class_graduation: date = date(2025, 11, 24)
    outage_days: int = 2


# --------------------------------------------------------------------------- #
@dataclass
class Academy:
    key: int
    name: str
    code: str
    pay_speed: float          # mean days to pay fees at term start
    never_pay_rate: float
    open_from_term: int = 0
    closes_after_term: int | None = None


@dataclass
class Pupil:
    pid: str
    first: str
    middle: str | None
    last: str | None
    raw_first: str
    raw_middle: str | None
    raw_last: str | None
    academy: int
    grade: int                # index into GRADES
    stream: str
    exempt: bool = False      # scholarship: always allowed in class
    active: bool = True
    withdrawn_on: int | None = None       # snapshot index
    visible_until: int | None = None      # last snapshot index shown after withdrawal
    paid_on: int = 0                       # snapshot index when this term's fees were paid
    second_due: int = 10**9                # pupils paying in two instalments: mid-term due date
    second_paid: int = 10**9
    stale_graduated_until: int = -1
    duplicate_of: str | None = None
    cleanup_on: int | None = None


@dataclass
class Generator:
    cfg: Config
    rng: np.random.Generator = field(init=False)

    def __post_init__(self):
        self.rng = np.random.default_rng(self.cfg.seed)
        self.used_ids: set[str] = set()
        self.class_sizes: dict[tuple[int, int], int] = {}
        self.pupils: dict[str, Pupil] = {}
        self.truth = {"duplicate_registrations": [], "stale_graduated_rows": 0,
                      "bad_rows": {}, "duplicate_rows": 0}

    # ------------------------------------------------------------ helpers
    def chance(self, p: float) -> bool:
        return bool(self.rng.random() < p)

    def pick(self, seq):
        return seq[int(self.rng.integers(len(seq)))]

    def new_id(self) -> str:
        while True:
            pid = str(int(self.rng.integers(100_000_000, 999_999_999)))
            if pid not in self.used_ids:
                self.used_ids.add(pid)
                return pid

    def place_name(self, taken: set[str]) -> str:
        while True:
            word = "".join(self.pick(ONSETS) + self.pick(VOWELS) for _ in range(int(self.rng.integers(2, 4))))
            word = word.capitalize()
            name = f"{word} {self.pick(PLACE_SUFFIXES)}" if self.chance(0.25) else word
            if name not in taken:
                return name

    def academy_code(self, name: str, taken: set[str]) -> str:
        letters = [c for c in name.upper() if c.isalpha()]
        for i in range(1, len(letters)):
            code = letters[0] + letters[i]
            if code not in taken:
                return code
        while True:
            code = chr(65 + int(self.rng.integers(26))) + chr(65 + int(self.rng.integers(26)))
            if code not in taken:
                return code

    # ------------------------------------------------------------ messy names
    def messy(self, name: str) -> str:
        """How a name might have been typed at registration."""
        r = self.rng.random()
        if r < 0.86:
            return name
        kind = self.pick(["dot", "comma", "lead_space", "trail_space", "upper", "lower", "mixed", "double"])
        if kind == "dot":
            return name + "."
        if kind == "comma":
            return "," + name.lower()
        if kind == "lead_space":
            return " " + name
        if kind == "trail_space":
            return name + "  "
        if kind == "upper":
            return name.upper()
        if kind == "lower":
            return name.lower()
        if kind == "mixed":
            cut = max(2, len(name) // 2)
            return name[:cut].upper() + name[cut:]
        return name.replace(" ", "  ") if " " in name else name + " "

    def make_names(self):
        first = self.pick(FIRST_NAMES)
        if self.chance(0.05):
            first = f"{first} {self.pick(FIRST_NAMES)}"
        middle = self.pick(FIRST_NAMES) if self.chance(0.35) else None
        last = self.pick(SURNAMES)
        if self.chance(0.01):
            last = f"{last}-{self.pick(SURNAMES)}"

        raw_first = self.messy(first)
        if " " in first and self.chance(0.1):
            raw_first = first.replace(" ", "_", 1).lower()
        raw_middle = self.messy(middle) if middle else ("." if self.chance(0.01) else None)
        raw_last = self.messy(last)
        if "-" in last and self.chance(0.3):
            raw_last = last.replace("-", "- ")
        if self.chance(0.004):           # surname never captured
            last, raw_last = None, None
        elif self.chance(0.001):         # a pupil number typed into the surname box
            last, raw_last = None, str(int(self.rng.integers(100_000_000, 999_999_999)))
        return first, middle, last, raw_first, raw_middle, raw_last

    # ------------------------------------------------------------ pupils
    def stream_for(self, academy: int, grade: int) -> str:
        n = self.class_sizes.get((academy, grade), 0)
        self.class_sizes[(academy, grade)] = n + 1
        return chr(ord("A") + n // STREAM_SIZE)

    def reassign_streams(self) -> None:
        """New school year: classes are re-formed, streams filled in order."""
        self.class_sizes = {}
        for p in self.pupils.values():
            if p.active:
                p.stream = self.stream_for(p.academy, p.grade)

    def add_pupil(self, academy: Academy, grade: int, snap: int) -> Pupil:
        first, middle, last, rf, rm, rl = self.make_names()
        p = Pupil(self.new_id(), first, middle, last, rf, rm, rl, academy.key, grade,
                  self.stream_for(academy.key, grade), exempt=self.chance(0.05))
        self.set_fees(p, academy, snap, snap)
        self.pupils[p.pid] = p
        # Registered twice by mistake; the copy is withdrawn when someone notices.
        if self.chance(0.004):
            dup = Pupil(self.new_id(), first, middle, last, self.messy(first), rm, rl,
                        academy.key, grade, p.stream, exempt=p.exempt, paid_on=p.paid_on,
                        duplicate_of=p.pid, cleanup_on=snap + int(self.rng.integers(10, 40)))
            self.pupils[dup.pid] = dup
            self.truth["duplicate_registrations"].append([p.pid, dup.pid])
        return p

    def set_fees(self, p: Pupil, academy: Academy, snap: int, term_start: int) -> None:
        """When this term's fees get paid. Some families pay in two instalments,
        the second due mid-term, so pupils can be sent home again later in term."""
        p.second_due = p.second_paid = 10**9
        if p.exempt:
            p.paid_on = snap
            return
        if self.chance(academy.never_pay_rate):
            p.paid_on = 10**9
            return
        if self.chance(0.45):          # paid before term started
            p.paid_on = snap
        elif self.chance(0.15):        # pays late in the term
            p.paid_on = snap + int(self.rng.integers(20, 50))
        else:
            p.paid_on = snap + int(self.rng.exponential(academy.pay_speed))
        if self.chance(0.3):
            p.second_due = max(term_start + 30, p.paid_on + 5)
            p.second_paid = p.second_due + int(self.rng.exponential(academy.pay_speed * 1.5))

    def withdraw(self, p: Pupil, snap: int) -> None:
        p.active = False
        p.withdrawn_on = snap
        p.visible_until = snap + int(self.rng.integers(2, 10))

    # ------------------------------------------------------------ calendar
    def snapshot_dates(self) -> tuple[list[date], list[int]]:
        dates, term_of = [], []
        for t, (start, end) in enumerate(self.cfg.terms):
            d = start
            while d <= end:
                if d.weekday() < 5:
                    dates.append(d)
                    term_of.append(t)
                d += timedelta(days=1)
        return dates, term_of

    # ------------------------------------------------------------ run
    def run(self):
        cfg, rng = self.cfg, self.rng
        dates, term_of = self.snapshot_dates()

        # Academies: one opens at the start of term 2, one closes after term 2.
        names, codes = set(), set()
        academies: list[Academy] = []
        for k in range(cfg.academies + 1):
            name = self.place_name(names)
            names.add(name)
            code = self.academy_code(name, codes)
            codes.add(code)
            academies.append(Academy(k, name, code, pay_speed=float(rng.uniform(3, 15)),
                                     never_pay_rate=float(rng.uniform(0.01, 0.06))))
        opening = academies[-1]
        opening.open_from_term = 1
        closing = academies[int(rng.integers(cfg.academies))]
        closing.closes_after_term = 1

        # Exports that never happened (system outage): mid-term only, so the gap
        # is visible between two exported school days.
        term_starts = {i for i in range(len(dates)) if i == 0 or term_of[i] != term_of[i - 1]}
        term_ends = {i - 1 for i in term_starts if i > 0} | {len(dates) - 1}
        candidates = [i for i in range(len(dates))
                      if not {i - 1, i, i + 1} & (term_starts | term_ends)]
        outages = set(rng.choice(candidates, size=cfg.outage_days, replace=False).tolist())

        rows: list[list] = []
        events = {"rollover": None}
        for snap, (d, term) in enumerate(zip(dates, term_of)):
            if snap in term_starts:
                self.start_term(snap, term, d, academies, closing, opening, events)

            # Joiners: mostly in the first three weeks of a term.
            term_start = max(i for i in term_starts if i <= snap)
            week_in_term = (snap - term_start) // 5
            for a in academies:
                if not self.is_open(a, term):
                    continue
                rate = 0.35 if week_in_term < 3 else 0.03
                for _ in range(int(rng.poisson(rate))):
                    grade = int(rng.choice(10, p=[.2, .15, .12, .12, .09, .08, .07, .07, .06, .04]))
                    self.add_pupil(a, grade, snap)

            # Withdrawals, and clean-up of duplicate registrations.
            for p in self.pupils.values():
                if not p.active:
                    continue
                if p.cleanup_on is not None and snap >= p.cleanup_on:
                    self.withdraw(p, snap)
                    continue
                unpaid_late = p.paid_on > snap and snap - term_start > 15
                hazard = 0.004 if unpaid_late else 0.0003
                if self.chance(hazard):
                    self.withdraw(p, snap)

            if snap in outages:
                continue
            rows.extend(self.export_day(snap, d, academies, term))

        # Export glitches: a few rows twice, a few broken rows.
        rows = self.add_glitches(rows, dates, outages)

        manifest = {
            "seed": cfg.seed,
            "rows": len(rows),
            "snapshot_dates": len(dates) - len(outages),
            "first_date": str(dates[0]),
            "last_date": str(dates[-1]),
            "outage_dates": sorted(str(dates[i]) for i in outages),
            "academies": len(academies),
            "academy_codes": {a.name: a.code for a in academies},
            "opened_academy": {"name": opening.name, "first_date": str(dates[term_of.index(1)])},
            "closed_academy": {"name": closing.name,
                               "last_date": str(max(d for i, d in enumerate(dates) if term_of[i] == 1 and i not in outages))},
            "pupils": len({r[2] for r in rows if r[2]}),
            **events,
            **self.truth,
        }
        truth_pupils = [
            {"pupil_id": p.pid, "first_name": p.first, "middle_name": p.middle, "last_name": p.last}
            for p in self.pupils.values()
        ]
        return rows, manifest, truth_pupils

    def is_open(self, a: Academy, term: int) -> bool:
        if term < a.open_from_term:
            return False
        return a.closes_after_term is None or term <= a.closes_after_term

    def start_term(self, snap, term, d, academies, closing, opening, events):
        rng = self.rng
        by_key = {a.key: a for a in academies}
        new_year = term > 0 and self.cfg.terms[term][0].year > self.cfg.terms[term - 1][1].year

        # Withdrawn pupils from last term are no longer exported.
        for p in self.pupils.values():
            if not p.active:
                p.visible_until = min(p.visible_until or snap, snap - 1)

        if new_year:
            leavers = promoted = 0
            for p in list(self.pupils.values()):
                if not p.active:
                    continue
                if p.grade == PRIMARY_7:
                    p.active, p.visible_until = False, snap - 1
                    leavers += 1
                    continue
                if self.chance(0.03):          # repeats the year
                    continue
                if p.grade == TOP_CLASS and self.chance(0.06):
                    p.stale_graduated_until = snap + 4
                p.grade += 1
                promoted += 1
            self.reassign_streams()
            for a in academies:
                if self.is_open(a, term):
                    for _ in range(int(rng.normal(self.cfg.mean_pupils * 0.15, 4))):
                        self.add_pupil(a, 0, snap)
            events["rollover"] = {"date": str(d), "primary7_left": leavers, "promoted": promoted}

        if term == 0 or (term == 1 and opening.open_from_term == 1):
            starters = [a for a in academies if a.open_from_term == term]
            for a in starters:
                size = self.cfg.mean_pupils if term == 0 else int(self.cfg.mean_pupils * 0.5)
                n = max(30, int(rng.normal(size, size * 0.3)))
                weights = np.array([.12, .11, .11, .12, .1, .1, .09, .09, .08, .08])
                for g in rng.choice(10, size=n, p=weights / weights.sum()):
                    self.add_pupil(a, int(g), snap)

        # Closed academy: its pupils move to another academy.
        if closing.closes_after_term is not None and term == closing.closes_after_term + 1:
            others = [a for a in academies if a.key != closing.key and self.is_open(a, term)]
            for p in self.pupils.values():
                if p.active and p.academy == closing.key:
                    p.academy = self.pick(others).key

        # A few ordinary transfers at the start of terms 2 and 3.
        if 0 < term and not new_year:
            open_keys = [a.key for a in academies if self.is_open(a, term)]
            for p in self.pupils.values():
                if p.active and self.chance(0.004):
                    p.academy = self.pick(open_keys)

        # Fees for the new term.
        for p in self.pupils.values():
            if p.active:
                self.set_fees(p, by_key[p.academy], snap, snap)

    def status(self, p: Pupil, snap: int, d: date) -> str:
        if not p.active:
            return WITHDRAWN
        if snap <= p.stale_graduated_until:
            self.truth["stale_graduated_rows"] += 1
            return GRADUATED
        if p.grade == PRIMARY_7 and d > self.cfg.p7_exams_end and d.year == self.cfg.p7_exams_end.year:
            return GRADUATED
        if p.grade == TOP_CLASS and d >= self.cfg.top_class_graduation and d.year == self.cfg.top_class_graduation.year:
            return GRADUATED
        if snap < p.paid_on or p.second_due <= snap < p.second_paid:
            return NOT_ALLOWED
        return ALLOWED

    def export_day(self, snap, d, academies, term):
        rng = self.rng
        style = {a.key: (self.chance(0.5), self.chance(0.35), self.chance(0.3)) for a in academies}
        names = {a.key: a for a in academies}
        out = []
        for p in self.pupils.values():
            if not p.active and (p.visible_until is None or snap > p.visible_until):
                continue
            a = names[p.academy]
            with_code, lower_stream, compact_grade = style[a.key]
            grade_id, grade_name = GRADES[p.grade]
            if compact_grade:
                grade_name = grade_name.replace("Primary ", "Primary")
            out.append([
                d.isoformat(),
                f"{a.name}-{a.code}" if with_code else a.name,
                p.pid, p.raw_first, p.raw_middle, p.raw_last,
                self.status(p, snap, d),
                grade_id, grade_name,
                p.stream.lower() if lower_stream else p.stream,
            ])
        rng.shuffle(out)
        return out

    def add_glitches(self, rows, dates, outages):
        rng = self.rng
        exported = sorted({r[0] for r in rows})
        out = list(rows)
        # Three days where part of the export was written twice.
        for day in rng.choice(exported, size=3, replace=False):
            day_rows = [r for r in rows if r[0] == day]
            k = max(1, len(day_rows) // 100)
            picks = rng.choice(len(day_rows), size=k, replace=False)
            out.extend(list(day_rows[i]) for i in picks)
            self.truth["duplicate_rows"] += k
        # Broken rows.
        bad = {"invalid_pupil_id": 0, "invalid_snapshot_date": 0, "unknown_grade_id": 0}
        for _ in range(12):
            r = list(rows[int(rng.integers(len(rows)))])
            kind = self.pick(list(bad))
            if kind == "invalid_pupil_id":
                r[2] = ""
            elif kind == "invalid_snapshot_date":
                r[0] = ""
            else:
                r[7], r[8] = 0, "Unknown"
            out.append(r)
            bad[kind] += 1
        self.truth["bad_rows"] = bad
        return out


# --------------------------------------------------------------------------- #
def write_exports(rows, out_dir: Path, xlsx_month: str | None = None) -> list[Path]:
    """One CSV per month. Rows with no date go into the month of the row before them."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("academy_snapshots_*"):
        old.unlink()
    by_month: dict[str, list] = {}
    last_month = None
    for r in rows:
        month = r[0][:7] if r[0] else last_month
        last_month = month
        by_month.setdefault(month, []).append(r)
    paths = []
    for month in sorted(by_month):
        path = out_dir / f"academy_snapshots_{month}.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(COLUMNS)
            w.writerows(by_month[month])
        paths.append(path)
        if month == xlsx_month:
            # Typed cells (dates, numbers) so the SSIS Excel source sees the column types it expects.
            import pandas as pd
            df = pd.DataFrame(by_month[month], columns=COLUMNS)
            df["SnapshotDate"] = pd.to_datetime(df["SnapshotDate"], errors="coerce")
            df["PupilID"] = pd.to_numeric(df["PupilID"], errors="coerce")
            df["GradeId"] = pd.to_numeric(df["GradeId"], errors="coerce")
            df.to_excel(path.with_suffix(".xlsx"), index=False, sheet_name="Data")
    return paths


def write_full_year_xlsx(rows, path: Path) -> Path:
    """Every row in one workbook (sheet "Data"), so the SSIS package can load the
    whole year in one run. Excel holds at most 1,048,576 rows per sheet."""
    import pandas as pd
    if len(rows) >= 1_048_576:
        raise ValueError(f"{len(rows):,} rows do not fit in one Excel sheet; use fewer academies")
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["SnapshotDate"] = pd.to_datetime(df["SnapshotDate"], errors="coerce")
    df["PupilID"] = pd.to_numeric(df["PupilID"], errors="coerce")
    df["GradeId"] = pd.to_numeric(df["GradeId"], errors="coerce")
    df.to_excel(path, index=False, sheet_name="Data")
    return path


def generate(cfg: Config = Config(), out_dir: Path = DEFAULT_OUT, truth_dir: Path = DEFAULT_TRUTH,
             xlsx_month: str | None = None, xlsx_all: bool = False) -> dict:
    rows, manifest, truth_pupils = Generator(cfg).run()
    paths = write_exports(rows, Path(out_dir), xlsx_month)
    if xlsx_all:
        paths.append(write_full_year_xlsx(rows, Path(out_dir) / "academy_snapshots_full_year.xlsx"))
    truth_dir = Path(truth_dir)
    truth_dir.mkdir(parents=True, exist_ok=True)
    (truth_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
        
    with open(truth_dir / "pupils.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(truth_pupils[0]))
        w.writeheader()
        w.writerows(truth_pupils)
    manifest["files"] = [str(p) for p in paths]
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate synthetic academy snapshot exports.")
    ap.add_argument("--seed", type=int, default=Config.seed)
    ap.add_argument("--academies", type=int, default=Config.academies)
    ap.add_argument("--mean-pupils", type=int, default=Config.mean_pupils)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--truth", type=Path, default=DEFAULT_TRUTH)
    ap.add_argument("--xlsx-month", help="also write this month (YYYY-MM) as .xlsx, e.g. for the SSIS package")
    ap.add_argument("--xlsx-all", action="store_true", help="also write the whole year as one .xlsx, for the SSIS package")
    args = ap.parse_args(argv)
    cfg = Config(seed=args.seed, academies=args.academies, mean_pupils=args.mean_pupils)
    m = generate(cfg, args.out, args.truth, args.xlsx_month, args.xlsx_all)
    print(f"{m['rows']:,} rows, {m['pupils']:,} pupils, {m['academies']} academies, "
          f"{m['snapshot_dates']} school days -> {len(m['files'])} files in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
