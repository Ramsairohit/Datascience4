"""Export a read-only client for the model that actually passed the release gate."""

import csv
import hashlib
import json
import os
import shutil
from pathlib import Path

from .data import FEATURES, LAGS, REGIONS, calendar_cycle, read_archive
from .registry import load

DEST = Path("dist")


def portable(version, model, meta):
    payload = dict(
        version=version,
        regions=REGIONS,
        calibration=meta["calibration"],
        family=meta["name"],
        features=FEATURES,
        lags=LAGS,
        trained=meta["trained_through"],
        calibrated=meta["calibrated_through"],
        revision=os.environ.get("GITHUB_SHA", meta["code_sha"])[:12],
    )
    # Cross-platform libm differences can flip exact tree threshold ties.
    payload["annual"] = [calendar_cycle(day) for day in range(1, 367)]
    if meta["name"] == "boost":
        # The internal tree representation is version-specific. The lock pins sklearn.
        # Every leaf already includes learning_rate. No missing values reach the trees.
        payload["intercept"] = float(model._baseline_prediction[0, 0])
        trees = []
        for stage in model._predictors:
            if len(stage) != 1 or stage[0].nodes["is_categorical"].any():
                raise ValueError("Unsupported estimator. Keep the previous deployment.")
            trees.append(
                [
                    [float(n["value"])]
                    if n["is_leaf"]
                    else [
                        int(n["feature_idx"]),
                        float(n["num_threshold"]),
                        int(n["left"]),
                        int(n["right"]),
                    ]
                    for n in stage[0].nodes
                ]
            )
        payload["trees"] = trees
    elif meta["name"] == "ridge":
        payload.update(intercept=float(model.intercept_), coef=model.coef_.tolist())
    else:
        raise ValueError("Publish only a trained candidate")
    return payload


def build():
    version, model, meta = load()
    report = json.loads(Path("reports/evaluation.json").read_text())
    if not meta["gate"]["approved"] or report["versions"]["candidate"] != version:
        raise ValueError("Release and scorecard must match before export")
    archive, audit = read_archive()
    if audit["sha256"] != meta["data_sha"]:
        raise ValueError("Input snapshot mismatch")
    # Bundle only the window needed for the replay and user-entered scenarios.
    by_day = {str(d): v for d, v in sorted(archive.items()) if str(d) >= "2023-06-02"}
    with Path("reports/holdout.csv").open() as f:
        rows = list(csv.DictReader(f))
    data = portable(version, model, meta)
    data.update(
        history=by_day,
        first=report["test_start"],
        last=report["test_end"],
        scores=report["test"][meta["name"]],
        gain=report["relative_gain_pct"],
        regional=report["test_regions"][meta["name"]],
    )
    if len(rows) != data["scores"]["n"] or len(by_day) != len(rows) // len(REGIONS) + 29:
        raise ValueError("Unexpected historical coverage")
    DEST.mkdir(exist_ok=True)
    for file in ("index.html", "app.mjs", "predict.mjs", "site.css"):
        shutil.copyfile(Path("web") / file, DEST / file)
    shutil.copyfile("reports/replay.html", DEST / "replay.html")
    (DEST / "model.json").write_text(
        json.dumps(data, allow_nan=False, separators=(",", ":")), encoding="utf8"
    )
    checksums = {
        f: hashlib.sha256((DEST / f).read_bytes()).hexdigest()
        for f in ["index.html", "app.mjs", "predict.mjs", "site.css", "replay.html", "model.json"]
    }
    (DEST / "release.json").write_text(
        json.dumps(
            dict(
                version=version,
                revision=data["revision"],
                family=meta["name"],
                forecast_count=len(rows),
                sha256=checksums,
            )
        ),
        encoding="utf8",
    )
    print("Web release", version, "rows", len(rows))


if __name__ == "__main__":
    build()
