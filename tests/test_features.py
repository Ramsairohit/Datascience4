import csv
from datetime import date

import pytest

from peakcast.data import FEATURES, ONE, REGIONS, clean, features, history_dates, read_archive

DAY = date(2024, 4, 28)


def sample():
    return dict(zip(history_dates(DAY), range(100, 128), strict=True))


def test_cutoff_and_lags():
    hist = sample()
    assert max(hist) == DAY - 2 * ONE
    x, scale = features("Delhi", DAY, hist)
    for lag in (2, 7, 28):
        assert x[FEATURES.index(f"lag_{lag}_relative")] * scale == pytest.approx(hist[DAY - lag * ONE])
    assert len(x) == len(FEATURES)


@pytest.mark.parametrize("lag", [0, 1, 30, -1])
def test_outside_window_rejected(lag):
    hist = sample()
    hist.pop(DAY - 5 * ONE)
    hist[DAY - lag * ONE] = 12345
    with pytest.raises(ValueError):
        features("Delhi", DAY, hist)


@pytest.mark.parametrize("lag", [2, 7, 29])
def test_critical_gaps(lag):
    hist = sample()
    del hist[DAY - lag * ONE]
    with pytest.raises(ValueError):
        features("Delhi", DAY, hist)


def test_fill_is_causal():
    hist = sample()
    del hist[DAY - 4 * ONE]
    x, scale = features("Gujarat", DAY, hist)
    assert x[FEATURES.index("lag_4_relative")] * scale == pytest.approx(hist[DAY - 5 * ONE])
    assert x[FEATURES.index("missing")] == 1


def test_data_integrity(tmp_path):
    data, audit = read_archive()
    assert len(data) == 3890
    assert audit["repeated_rows"] == 55 and audit["missing_dates"] == 236
    path = tmp_path / "bad.csv"
    path.write_text("changed")
    with pytest.raises(ValueError, match="SHA-256"):
        read_archive(path)


def test_duplicate_conflict_is_order_invariant():
    rows = [
        dict(Date=str(d), **dict.fromkeys(REGIONS, v))
        for d, v in [(DAY, 23), (DAY, 23), (DAY - ONE, 23), (DAY - ONE, 22)]
    ]
    a, audit = clean(rows)
    assert list(a) == [DAY]
    assert clean(rows[::-1]) == (a, audit)
    assert audit["conflicting_dates"] == [str(DAY - ONE)]


def test_target_labels_independent_of_csv_order():
    with open("data/corrected_peak_met_MW.csv") as f:
        rows = list(csv.DictReader(f))
    assert clean(rows[::-1])[0] == read_archive()[0]
