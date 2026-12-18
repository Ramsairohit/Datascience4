"""Reproduce the historical benchmark, register versions and prepare a release."""

import argparse
import csv
import json
from datetime import date
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits

from . import registry
from .data import FEATURES, REGIONS, panel, read_archive, records
from .models import BASELINES, PARAMS, by_region, calibrate, fit, gate, predict, score

FOLDS = (2020, 2021, 2022)
CAL_START, CAL_END, HOLDOUT = "2023-01-01", "2023-06-29", "2023-07-01"
REPORTS = Path("reports")


def evaluate(data):
    x, scale, y, days, regions = data
    names = [*BASELINES, *PARAMS]
    pieces = {n: [] for n in names}
    actual, group, folds = [], [], []
    for year in FOLDS:
        # For the first target on Jan 1, Dec 30 is the last fully observed day.
        train = days <= f"{year - 1}-12-30"
        val = (days >= f"{year}-01-01") & (days <= f"{year}-12-31")
        actual.append(y[val])
        group.append(regions[val])
        fold = dict(year=year, train_end=days[train][-1], train_n=int(train.sum()), metrics={})
        for n in names:
            model = n if n in BASELINES else fit(n, x[train], scale[train], y[train])
            pred = predict(model, x[val], scale[val])
            pieces[n].append(pred)
            fold["metrics"][n] = score(y[val], pred)
        folds.append(fold)
    all_y, groups = np.concatenate(actual), np.concatenate(group)
    preds = {n: np.concatenate(v) for n, v in pieces.items()}
    scores = {n: score(all_y, p) for n, p in preds.items()}
    slices = {n: by_region(all_y, p, groups) for n, p in preds.items()}
    best = min(PARAMS, key=lambda n: scores[n]["wape_pct"])
    base = min(BASELINES, key=lambda n: scores[n]["wape_pct"])
    decision = gate(scores[best], scores[base], slices[best], slices[base])
    return dict(
        folds=folds,
        validation=scores,
        validation_regions=slices,
        candidate=best,
        baseline=base,
        gate=decision,
    )


def track(report, root):
    import mlflow

    mlflow.set_tracking_uri(f"sqlite:///{(root / 'experiments.db').resolve().as_posix()}")
    mlflow.set_experiment("peakcast-india")
    for n, overall in report["validation"].items():
        with mlflow.start_run(run_name=n):
            mlflow.log_params(
                dict(
                    family=n,
                    **PARAMS.get(n, {}),
                    data_sha=report["audit"]["sha256"],
                    code_sha=report["code_sha"],
                    cutoff="D-2",
                )
            )
            mlflow.log_metrics({f"validation_{k}": v for k, v in overall.items()})
            for fold in report["folds"]:
                mlflow.log_metric("fold_wape", fold["metrics"][n]["wape_pct"], step=fold["year"])
            if n == report["candidate"]:
                mlflow.set_tag("gate_passed", str(report["gate"]["approved"]))
                mlflow.log_metric("test_wape", report["test"][n]["wape_pct"])
                mlflow.log_dict(report, "evaluation.json")


@threadpool_limits.wrap(limits=1)
def train(use_mlflow=False):
    series, audit = read_archive()
    data, skipped = panel(series)
    x, scale, y, days, regions = data
    report = evaluate(data)
    best, base = report["candidate"], report["baseline"]
    train_mask = days <= "2022-12-30"
    cal_mask = (days >= CAL_START) & (days <= CAL_END)
    test_mask = days >= HOLDOUT
    model = fit(best, x[train_mask], scale[train_mask], y[train_mask])
    code_sha = registry.sha(
        b"".join(p.read_bytes().replace(b"\r\n", b"\n") for p in sorted(Path("peakcast").glob("*.py")))
    )
    report.update(
        audit=audit,
        skipped_by_year=skipped,
        code_sha=code_sha,
        params=PARAMS,
        features=FEATURES,
        panel_n=len(y),
        train_n=int(train_mask.sum()),
        calibration_n=int(cal_mask.sum()),
        test_start=HOLDOUT,
        test_end=days[-1],
        test={},
        test_regions={},
    )
    versions = {}
    predictions = {}
    root = registry.ROOT
    evaluation_id = registry.sha(
        json.dumps(
            [audit["sha256"], REGIONS, FOLDS, FEATURES, report["folds"][0]["metrics"][base]["n"]]
        ).encode()
    )
    for role, name, fitted in (("baseline", base, base), ("candidate", best, model)):
        cp = predict(fitted, x[cal_mask], scale[cal_mask])
        offsets = calibrate(y[cal_mask], cp, scale[cal_mask], regions[cal_mask])
        meta = dict(
            name=name,
            role=role,
            calibration=offsets,
            data_sha=audit["sha256"],
            code_sha=code_sha,
            evaluation_id=evaluation_id,
            validation_wape=report["validation"][name]["wape_pct"],
            gate=report["gate"],
            features=FEATURES,
            trained_through="2022-12-30",
            calibrated_through=CAL_END,
        )
        versions[role] = registry.save(fitted, meta)
        predicted = predict(fitted, x[test_mask], scale[test_mask])
        upper = predicted + scale[test_mask] * np.array([offsets[r] for r in regions[test_mask]])
        predictions[name] = predicted, upper
        report["test"][name] = score(y[test_mask], predicted)
        report["test"][name]["upper_coverage_pct"] = float(100 * np.mean(y[test_mask] <= upper))
        report["test_regions"][name] = by_region(y[test_mask], predicted, regions[test_mask])
        for r in REGIONS:
            sel = regions[test_mask] == r
            report["test_regions"][name][r]["upper_coverage_pct"] = float(
                100 * np.mean(y[test_mask][sel] <= upper[sel])
            )
    for n in BASELINES:
        if n != base:
            report["test"][n] = score(y[test_mask], predict(n, x[test_mask], scale[test_mask]))
    report["relative_gain_pct"] = 100 * (
        1 - report["test"][best]["wape_pct"] / report["test"][base]["wape_pct"]
    )
    report["versions"] = versions
    if use_mlflow:
        track(report, root)
    registry.write_json(root / "pending.json", versions)
    if not registry.state()["active"]:
        registry.switch("bootstrap")
    REPORTS.mkdir(exist_ok=True)
    registry.write_json(REPORTS / "evaluation.json", report)
    registry.write_json(root / versions["candidate"] / "evaluation.json", report)
    with (REPORTS / "holdout.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            ["target", "region", "actual", "forecast", "upper", "baseline", "baseline_upper"]
        )
        for row in zip(
            days[test_mask],
            regions[test_mask],
            y[test_mask],
            *predictions[best],
            *predictions[base],
            strict=True,
        ):
            writer.writerow([*row[:2], *(round(v, 4) for v in row[2:])])
    day = date.fromisoformat(days[-1])
    hist = records(series, "Maharashtra", day)
    registry.write_json(
        Path("examples/request.json"),
        dict(region="Maharashtra", target=str(day), history={str(d): v for d, v in hist.items()}),
    )
    print(
        json.dumps(
            {k: report[k] for k in ("validation", "gate", "test", "relative_gain_pct", "versions")},
            indent=2,
        )
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mlflow", action="store_true", help="Record all five experiments in local MLflow"
    )
    train(parser.parse_args().mlflow)
