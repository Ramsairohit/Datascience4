"""Write a single-file, offline chart backed by the scored rows."""

import csv
import json
from pathlib import Path

from .models import BASELINES


def render():
    folder = Path("reports")
    summary = json.loads((folder / "evaluation.json").read_text())
    if summary["baseline"] not in BASELINES:
        raise ValueError("Unknown reference forecast")
    series = {}
    with (folder / "holdout.csv").open() as f:
        for r in csv.DictReader(f):
            series.setdefault(r["region"], []).append(
                [r["target"], *(float(r[k]) for k in ("actual", "forecast", "upper", "baseline"))]
            )
    obj = dict(
        data=series,
        score=summary["test"][summary["candidate"]],
        base=summary["test"][summary["baseline"]],
        gain=summary["relative_gain_pct"],
        baseline=summary["baseline"],
        candidate=summary["candidate"],
    )
    html = Path(__file__).with_name("template.html").read_text(encoding="utf8")
    (folder / "replay.html").write_text(
        html.replace("__PAYLOAD__", json.dumps(obj, separators=(",", ":")).replace("<", "\\u003c")),
        encoding="utf8",
    )


if __name__ == "__main__":
    render()
