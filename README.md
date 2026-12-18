# PeakCast India

[![Build, Docker test and deployment](https://github.com/Ramsairohit/Datascience4/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/Ramsairohit/Datascience4/actions/workflows/verify.yml)

**[Run the live forecast](https://ramsairohit.github.io/Datascience4/)** · [Explore the backtest](https://ramsairohit.github.io/Datascience4/replay.html) · [Deployed version](https://ramsairohit.github.io/Datascience4/release.json)

**Forecast tomorrow’s peak power supplied in eight Indian regions. Catch days when a good point forecast still leaves too little headroom.**

At 10 a.m. IST, a planning analyst needs an estimate for tomorrow and a higher scenario for review. PeakCast trains on historical daily peaks, compares five approaches, checks each region, serves a versioned forecast and scores it when the outcome becomes available. This is a historical ML engineering demonstration. No grid operations depend on it.

| Historical holdout | Model | Strongest validation baseline |
| --- | ---: | ---: |
| Weighted absolute percentage error (WAPE) | **3.97%** | 4.94% |
| Mean absolute error | **594 MW** | 740 MW |
| 95th percentile of absolute error | **1,882 MW** | 2,223 MW |
| Share below or at the upper estimate | 90.31% | 91.63% |

**19.65% relative WAPE reduction** across 2,424 region-day forecasts from 1 July 2023 to 28 April 2024. The baseline averages the last completed day's peak and the peak one week before the target. Each forecast can use newly available history, while the fitted model remains fixed.

![Gujarat historical replay with observed power, forecast and upper estimate](docs/gujarat.png)

**What went wrong in Gujarat?** Over 5 August to 1 September 2023, WAPE was 4.53% against 6.70% for the baseline. Only 17 of 28 peaks fell within the upper estimate. The [monitor](reports/incident.json) flagged this before the final replay window. It would be premature to promise a safe capacity buffer.

[Model card](docs/MODEL_CARD.md) · [Release and recovery](docs/OPERATIONS.md) · [Scored rows](reports/holdout.csv) · [Evaluation](reports/evaluation.json) · [Data attribution](data/README.md)

## Try the demo

On the live site, select **Explore a missed peak** to investigate Gujarat on 1 September 2023. Choose **Custom data** to enter 28 peak readings, then download a forecast. The site runs the exported model directly in your browser. Custom readings stay on your device. The historical archive ends on 28 April 2024.

Open **[reports/replay.html](reports/replay.html)** from the downloaded folder in a browser. It contains the data and chart code, with no server or external scripts. Choose Gujarat, set **All 303 days**, and select **Largest miss**. The largest absolute miss is an overestimate on 27 November. The largest underestimate occurred on 1 September.

To rebuild the models and start the API, run this in the project folder with Python 3.12 and [uv](https://docs.astral.sh/uv/). The first run downloads Python dependencies. The data is bundled.

```shell
uv run --no-project --python 3.12 --with-requirements requirements.txt -m peakcast.pipeline --release --serve
```

Go to [the replay](http://127.0.0.1:8000/replay), [API docs](http://127.0.0.1:8000/docs), [health](http://127.0.0.1:8000/health) or [metrics](http://127.0.0.1:8000/metrics). The root endpoint returns a ready-to-send request. In another PowerShell window run the following.

```powershell
$body = Get-Content -Raw examples/request.json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/forecast -ContentType application/json -Body $body
```

For Maharashtra on 28 April 2024, the example returned **26,413.04 MW**, with a **27,202.04 MW** upper estimate. The recorded peak was 27,184 MW. The example uses readings through 26 April. Stop the service with Ctrl+C.

## Architecture

```mermaid
flowchart LR
    A[Checksummed CSV] --> B[Calendar and quality checks]
    B --> C[Shared features through D minus 2]
    C --> D[Three expanding validation windows]
    D --> E[Model and region checks]
    D -. optional .-> F[MLflow tracking]
    E --> G[Calibration and historical replay]
    G --> H[Versioned local registry]
    H --> I[FastAPI]
    H --> N[Export trees and calendar features]
    N --> O[Compare all 2424 forecasts in Node]
    O --> P[GitHub Pages]
    C --> I
    G --> J[SQLite forecasts]
    B --> K[Delayed actuals]
    K --> J
    J --> L[28-day quality alerts]
    L --> M[Human review]
    M -. release or rollback .-> H
```

- **Batch evidence** lives in `reports/`. The monitor replays the candidate's scored batch. The API exposes separate process counters. Online requests do not enter the historical evaluation.
- **Deployment** starts on a simple baseline. A release requires explicit promotion and a passing validation decision. The process loads one model on startup. A rollback changes the pointer and needs a restart.
- **Public deployment** serves the model, forecast desk and evaluation dashboard on GitHub Pages. The exported artifact contains only numeric model parameters, metadata and the historical replay window. There is no Python server on Pages.
- **FastAPI** is packaged as a separate Docker service. It supports optional bearer authentication, request limits and process metrics. The included [Render blueprint](render.yaml) targets a free web service with a generated API key. No Render account is needed to use the public browser demo.
- **Scope** is a portfolio deployment with real inference on a fixed historical model. A live upstream feed, shared release store, ongoing ground-truth collection and an operational owner are required for a grid pilot.

## How a release is verified

The [workflow](.github/workflows/verify.yml) trains from the signed-off data hash, checks the release criteria, runs the tests and compares each browser point forecast, upper estimate and baseline against Python within 0.01 MW. It builds the Docker image and exercises public and private modes on a Linux runner. On main, a passing build deploys the site and checks that the SHA-256 of each published asset matches the tested release.

To reproduce the web build after running the Python pipeline with `--release`, use Node.js 20 or later and Python from the development environment.

```shell
python -m peakcast.export
node web/check.mjs
python -m http.server 8080 --bind 127.0.0.1 --directory dist
```

Open [the local forecast desk](http://127.0.0.1:8080/). Run `python scripts/check_live.py` separately to check the deployed site.

## Development setup

Use a fresh Python 3.12 virtual environment. On Windows with uv, use the following commands. On Linux or macOS replace the activation command with `source .venv/bin/activate`.

```powershell
uv venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -r tracking.txt
python -m peakcast.pipeline --mlflow --release
python -m pytest -q
ruff check .
ruff format --check .
python -m uvicorn peakcast.api:app --host 127.0.0.1 --port 8000
```

To use standard pip, create the environment with `python -m venv .venv` using Python 3.12, activate it and run `python -m pip install -r tracking.txt`. For a smaller install, use `requirements.txt` and omit `--mlflow`. Both dependency lists pin versions.

## Why these choices?

A once-daily forecast makes batch scoring a natural fit. FastAPI lets an analyst replay any supported region and supply fresh history using the same features. An input date after the cutoff returns HTTP 422. The [operations guide](docs/OPERATIONS.md) covers the model comparison, named alerts, smoke test, release history and container commands.

The project draws on [Machine Learning Zoomcamp](https://github.com/DataTalksClub/machine-learning-zoomcamp), [MLOps Zoomcamp](https://github.com/DataTalksClub/mlops-zoomcamp/tree/main/07-project), [Google Cloud’s MLOps architecture](https://docs.cloud.google.com/architecture/mlops-continuous-delivery-and-automation-pipelines-in-machine-learning) and [rolling forecast evaluation](https://otexts.com/fpp3/tscv.html).

Data from Kieran Hunt and Hannah Bloomfield (2025), [Daily electricity demand data for Indian states (2014–2024)](https://doi.org/10.5281/zenodo.14983362), version 1.0, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See the data notes for transformations.
