"""Run the benchmark, historical monitors, dashboard and optional local release."""

import argparse
from datetime import date
from pathlib import Path

from . import registry
from .dashboard import render
from .monitor import replay
from .train import train


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mlflow", action="store_true", help="Requires tracking.txt")
    parser.add_argument(
        "--release", action="store_true", help="Activate the candidate if the gate passes"
    )
    parser.add_argument("--serve", action="store_true", help="Start a local API after the pipeline")
    args = parser.parse_args()
    train(use_mlflow=args.mlflow)
    incident = replay(date(2023, 9, 2))
    registry.write_json(Path("reports/incident.json"), incident)
    latest = replay(date(2024, 4, 29))
    render()
    if args.release:
        registry.switch("promote")
    print("Incident replay", incident["decision"], "| Last replay", latest["decision"])
    print("Active release", registry.state()["active"])
    if args.serve:
        import uvicorn

        uvicorn.run("peakcast.api:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
