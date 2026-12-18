"""Verify a running server with the frozen example and the independent CSV."""

import argparse
import csv
import os
from pathlib import Path

import httpx


def smoke(url):
    with httpx.Client(base_url=url, timeout=10, trust_env=False) as client:
        status = client.get("/health").raise_for_status().json()
        request = client.get("/").raise_for_status().json()
        if key_value := os.getenv("PEAKCAST_API_KEY"):
            client.headers["Authorization"] = "Bearer " + key_value
        result = client.post("/v1/forecast", json=request).raise_for_status().json()
        with Path("reports/holdout.csv").open() as f:
            record = next(
                row
                for row in csv.DictReader(f)
                if row["target"] == request["target"] and row["region"] == request["region"]
            )
        key = "forecast" if result["model"] in {"ridge", "boost"} else "baseline"
        if (
            status["version"] != result["version"]
            or abs(result["forecast_mw"] - float(record[key])) > 0.02
        ):
            raise RuntimeError("Batch and API forecasts disagree")
        bad = dict(request, history=dict(request["history"]))
        bad["history"][bad["target"]] = 999
        if client.post("/v1/forecast", json=bad).status_code != 422:
            raise RuntimeError("Leaked target accepted")
        print(result)
        print(client.get("/metrics").raise_for_status().text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    smoke(parser.parse_args().url)
