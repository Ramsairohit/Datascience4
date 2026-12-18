# Release and recovery guide

Run commands from the project root with the development environment active. Use one release writer at a time. The default working store is `runs/`. Set `PEAKCAST_HOME` to an isolated directory for a separate experiment. Local MLflow artifacts can also appear under `mlruns/`.

## Reproduce the lifecycle

1. Run `python -m peakcast.pipeline --mlflow`. It validates the data, compares models, calibrates the chosen family, records two versions, builds the report and replays two monitoring windows. A fresh registry starts on the baseline. Omit the flag for the smaller install.
2. Inspect `reports/evaluation.json` for fold dates, parameters, regional scores and gate reasons. Check `reports/incident.json` before deciding whether to release. The upper estimate is for exploratory use only.
3. Run `python -m peakcast.registry promote`, then `python -m peakcast.registry status`. A failed gate preserves the active pointer. If an existing version has equal or better validation performance, the release stays unchanged.
4. Start `python -m uvicorn peakcast.api:app --host 127.0.0.1 --port 8000`. In a second activated terminal run `python -m peakcast.smoke`. It checks the serving version, batch parity and rejection of future history.
5. Stop the server, run `python -m peakcast.registry rollback`, restart and repeat the smoke test. On a first release this returns to the baseline. Repeat promotion and restart to restore the tested candidate. The active process reads its model once.

MLflow tracking uses five named runs in `runs/experiments.db`. A separate local registry stores manifests, artifacts, their hashes, the active pointer and release events. List tracked metrics using Python.

```python
import sqlite3
with sqlite3.connect("runs/experiments.db") as db:
    print(db.execute("""
        SELECT runs.name, round(metrics.value, 3) FROM runs
        JOIN metrics ON metrics.run_uuid = runs.run_uuid
        WHERE metrics.key = 'validation_wape_pct' ORDER BY metrics.value
    """).fetchall())
```

## Investigate a quality alert

```shell
python -m peakcast.monitor --as-of 2023-09-02
python -m peakcast.monitor --as-of 2024-04-29
```

The first command yields REVIEW. Gujarat, Karnataka and Maharashtra have poor upper coverage. The second yields OK over 1 to 28 April 2024. Each replay updates `reports/monitor.json`. Alerts are retained under `runs/alerts/`. Pass `--fail-on-alert` to exit with status 2 on REVIEW for an external scheduler. The service itself does not send notifications.

1. SQLite joins baseline, prediction and observed peak by date and region for a version. The key prevents duplicate forecasts on retries. Only outcomes strictly earlier than the review date enter the 28-day window.
2. Fewer than 28 labels triggers an incomplete-data review. Check upstream availability, units and rejected rows first. Never train on an interpolated outcome.
3. When WAPE exceeds the baseline by more than 10% relative, compare the current and prior model on identical mature labels. Investigate a release change before rolling back.
4. When coverage is below 80%, withdraw confidence in the upper estimate, inspect recent signed residuals and assess recalibration on a separate time window. The 80% review threshold is a demonstration choice. The intended coverage is 90%.
5. A review never initiates automatic promotion. If an incident is caused by a serving regression, restore the previous compatible version and recheck `/health` plus known requests. Incorrect source readings require data repair.

## Package and test

```shell
docker build -t peakcast:local .
docker run --rm -p 127.0.0.1:8000:8000 peakcast:local
```

The build trains and promotes a model inside the training stage. The non-root serving stage carries the fitted model and reports. The host's registry is separate. Roll back a deployed container by restoring its previously tested image digest.

The [GitHub Actions workflow](../.github/workflows/verify.yml) runs lint, formatting, training, tests and a Docker smoke test. An optional manual run on main with the publish input enabled pushes that tested image to GHCR. Standard pushes and pull requests do not publish. Image publication is separate from deploying to a cloud service.

## Before a live pilot

- Replace the historical file with timestamped observations and a daily job that checks the D−2 watermark. Retain point-in-time revisions, monitor changed input distributions and persist predictions with issue time, model and input hash.
- Keep a fresh, untouched evaluation period. Replay the incumbent and challenger on the same records. The local registry deliberately rejects incompatible evaluation identifiers.
- Add protected storage, authenticated service access, rate limits, encrypted transport, tested backups and a monitored deployment. Restrict the model directory to trusted writers. Joblib deserialization can execute code. Checksums detect accidental changes and do not establish who wrote a file.
- Load-test against a defined latency objective, run a shadow pilot, establish per-region coverage targets with a planner and rehearse an image rollback. Record measured cost and impact only after a real pilot.
