"""Calendar-based feature construction shared by batch and web inference."""

import csv
import hashlib
import math
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

SOURCE = Path("data/corrected_peak_met_MW.csv")
DIGEST = "d2e46e45501d0a77cc13acac42cdd141ada4a8bbadae024897f999ea3d1b44ec"
REGIONS = (
    "Delhi",
    "Gujarat",
    "Karnataka",
    "Maharashtra",
    "Punjab",
    "Tamil Nadu",
    "Uttar Pradesh",
    "West Bengal",
)
LAGS = (2, 3, 4, 7, 8, 9, 14, 21, 28)
ONE = timedelta(days=1)
FEATURES = (
    [f"lag_{i}_relative" for i in LAGS]
    + [
        "recent_3",
        "recent_14",
        "recent_28",
        "std_7",
        "std_28",
        "missing",
        "annual_sin",
        "annual_cos",
    ]
    + [f"weekday_{i}" for i in range(7)]
    + list(REGIONS)
)


def read_archive(path=SOURCE):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != DIGEST:
        raise ValueError("Unrecognized data snapshot. Audit changes before updating the pinned SHA-256.")
    with path.open(encoding="utf-8-sig", newline="") as f:
        series, audit = clean(csv.DictReader(f))
    return series, dict(audit, sha256=digest)


def clean(rows):
    grouped = defaultdict(set)
    count = 0
    for row in rows:
        day = date.fromisoformat(row["Date"])
        numbers = tuple(float(row[r]) for r in REGIONS)
        if any(not math.isfinite(v) or not 0 < v <= 100_000 for v in numbers):
            raise ValueError(f"Invalid MW reading for {day}")
        grouped[day].add(numbers)
        count += 1
    if not grouped:
        raise ValueError("Empty archive")
    # Discard ambiguous days, irrespective of CSV row order.
    series = {d: next(iter(values)) for d, values in grouped.items() if len(values) == 1}
    audit = dict(
        raw_rows=count,
        distinct_dates=len(grouped),
        repeated_rows=count - len(grouped),
        missing_dates=(max(grouped) - min(grouped)).days + 1 - len(grouped),
        conflicting_dates=sorted(str(d) for d in grouped if d not in series),
        retained_dates=len(series),
        first=str(min(grouped)),
        last=str(max(grouped)),
    )
    return series, audit


def history_dates(target):
    return [target - ONE * k for k in range(29, 1, -1)]


def records(series, region, target):
    idx = REGIONS.index(region)
    return {d: series[d][idx] for d in history_dates(target) if d in series}


def calendar_cycle(day_number):
    theta = 2 * math.pi * (day_number - 1) / 365.25
    return math.sin(theta), math.cos(theta)


def features(region, target, history):
    """Input dates are local dates. Issue at 10am on D-1 with closed data through D-2."""
    days = history_dates(target)
    if region not in REGIONS or set(history) - set(days):
        raise ValueError("Unsupported region or reading outside D-29 through D-2")
    if any(d not in history for d in (days[0], days[-1], target - 7 * ONE)) or len(history) < 26:
        raise ValueError("Need D-29, D-7, D-2 and at least 26 of the 28 history days")
    values = []
    for day in days:
        # Only carry older values forward. Never fill a label or a required baseline input.
        value = history[day] if day in history else values[-1]
        if not math.isfinite(value) or not 0 < value <= 100_000:
            raise ValueError("Each peak must be finite and between 0 (exclusive) and 100000 MW")
        values.append(value)
    v = np.array(values)
    scale = v[-7:].mean()
    z = v / scale
    sine, cosine = calendar_cycle(target.timetuple().tm_yday)
    x = [z[1 - k] for k in LAGS]
    x.extend(
        [
            z[-3:].mean(),
            z[-14:].mean(),
            z.mean(),
            z[-7:].std(),
            z.std(),
            28 - len(history),
            sine,
            cosine,
        ]
    )
    x.extend(int(i == target.weekday()) for i in range(7))
    x.extend(int(region == r) for r in REGIONS)
    return x, scale


def panel(series):
    xs, scales, ys, dates, regions = [], [], [], [], []
    skipped = Counter()
    for day in sorted(series):
        for i, region in enumerate(REGIONS):
            hist = records(series, region, day)
            try:
                x, scale = features(region, day, hist)
            except ValueError:
                skipped[day.year] += 1
                continue
            xs.append(x)
            scales.append(scale)
            ys.append(series[day][i])
            dates.append(day.isoformat())
            regions.append(region)
    return (np.array(xs), np.array(scales), np.array(ys), np.array(dates), np.array(regions)), dict(
        skipped
    )
