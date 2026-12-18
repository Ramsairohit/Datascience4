"""Replay delayed labels. SQLite keys prevent duplicate scoring on retries."""

import argparse
import csv
import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from . import registry
from .data import ONE, REGIONS, read_archive

REPORTS = Path("reports")
WINDOW = 28


def ingest(conn, version, rows, series, as_of):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS forecast (
            version TEXT, day TEXT, region TEXT, point REAL NOT NULL, upper_mw REAL NOT NULL,
            baseline REAL NOT NULL, PRIMARY KEY (version, day, region));
        CREATE TABLE IF NOT EXISTS actual (
            day TEXT, region TEXT, mw REAL NOT NULL, PRIMARY KEY (day, region));
    """)
    forecasts = []
    labels = []
    for row in rows:
        d = date.fromisoformat(row["target"])
        if d - ONE > as_of:
            continue
        key = (str(d), row["region"])
        forecasts.append(
            (version, *key, float(row["forecast"]), float(row["upper"]), float(row["baseline"]))
        )
        # A peak on day D is assumed available the following morning.
        if d < as_of and d in series:
            labels.append((*key, series[d][REGIONS.index(row["region"])]))
    with conn:
        conn.executemany("INSERT OR IGNORE INTO forecast VALUES (?,?,?,?,?,?)", forecasts)
        conn.executemany("INSERT OR IGNORE INTO actual VALUES (?,?,?)", labels)


def check(conn, version, as_of):
    start = as_of - timedelta(days=WINDOW)
    scores = conn.execute(
        """
        SELECT f.region, COUNT(a.mw), 100*SUM(ABS(a.mw-f.point))/SUM(a.mw),
               100*SUM(ABS(a.mw-f.baseline))/SUM(a.mw),100*AVG(a.mw <= f.upper_mw)
        FROM forecast f LEFT JOIN actual a USING(day, region)
        WHERE f.version=? AND f.day>=? AND f.day<? GROUP BY f.region
        """,
        (version, str(start), str(as_of)),
    ).fetchall()
    data = {r: (n, w, b, c) for r, n, w, b, c in scores}
    regions = {}
    for region in REGIONS:
        n, w, b, c = data.get(region, (0, None, None, None))
        alerts = []
        if n < WINDOW:
            alerts.append("incomplete_labels")
        else:
            if w > b * 1.10:
                alerts.append("worse_than_baseline")
            if c < 80:
                alerts.append("low_upper_coverage")
        regions[region] = dict(n=n, wape_pct=w, baseline_wape_pct=b, coverage_pct=c, alerts=alerts)
    review = any(s["alerts"] for s in regions.values())
    return dict(
        as_of=str(as_of),
        version=version,
        start=str(start),
        end=str(as_of - ONE),
        decision="REVIEW" if review else "OK",
        regions=regions,
    )


def replay(as_of):
    report = json.loads((REPORTS / "evaluation.json").read_text())
    series, audit = read_archive()
    if audit["sha256"] != report["audit"]["sha256"]:
        raise ValueError("Snapshot mismatch")
    version = report["versions"]["candidate"]
    with (REPORTS / "holdout.csv").open() as f:
        rows = list(csv.DictReader(f))
    registry.ROOT.mkdir(exist_ok=True, parents=True)
    conn = sqlite3.connect(registry.ROOT / "monitor.db")
    try:
        ingest(conn, version, rows, series, as_of)
        result = check(conn, version, as_of)
    finally:
        conn.close()
    registry.write_json(REPORTS / "monitor.json", result)
    if result["decision"] == "REVIEW":
        registry.write_json(registry.ROOT / "alerts" / f"{version}-{as_of}.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, default=date(2024, 4, 29))
    parser.add_argument("--fail-on-alert", action="store_true")
    args = parser.parse_args()
    out = replay(args.as_of)
    print(json.dumps(out, indent=2))
    if args.fail_on_alert and out["decision"] == "REVIEW":
        raise SystemExit(2)
