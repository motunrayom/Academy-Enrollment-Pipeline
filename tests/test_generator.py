from datagen.generate import Config, Generator


def small():
    return Config(seed=3, academies=4, mean_pupils=60)


def test_same_seed_same_data():
    rows_a, manifest_a, _ = Generator(small()).run()
    rows_b, manifest_b, _ = Generator(small()).run()
    assert rows_a == rows_b
    assert manifest_a == manifest_b


def test_every_export_row_has_the_source_columns():
    rows, _, _ = Generator(small()).run()
    assert {len(r) for r in rows} == {10}


def test_exports_cover_school_days_only():
    rows, manifest, _ = Generator(small()).run()
    from datetime import date
    days = {date.fromisoformat(r[0]) for r in rows if r[0]}
    assert all(d.weekday() < 5 for d in days)
    assert len(days) == manifest["snapshot_dates"]


def test_no_pupil_twice_on_a_day_except_injected_duplicates():
    rows, manifest, _ = Generator(small()).run()
    keys = [(r[0], r[2]) for r in rows if r[0] and r[2]]
    extra = len(keys) - len(set(keys))
    assert extra <= manifest["duplicate_rows"] + sum(manifest["bad_rows"].values())
