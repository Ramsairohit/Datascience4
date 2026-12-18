import csv
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from peakcast import registry
from peakcast.api import app


def test_live_artifact_matches_batch():
    if not (registry.ROOT / "release.json").exists():
        pytest.skip("Run the pipeline to exercise the actual fitted release")
    request = json.loads(Path("examples/request.json").read_text())
    with Path("reports/holdout.csv").open() as f:
        row = next(
            r
            for r in csv.DictReader(f)
            if r["target"] == request["target"] and r["region"] == request["region"]
        )
    with TestClient(app) as client:
        result = client.post("/v1/forecast", json=request).json()
        baseline = result["model"] in {"last_closed", "last_week", "blend"}
        assert result["forecast_mw"] == pytest.approx(
            float(row["baseline" if baseline else "forecast"]), abs=0.01
        )
        assert result["upper_mw"] == pytest.approx(
            float(row["baseline_upper" if baseline else "upper"]), abs=0.01
        )
        assert client.get("/replay").status_code == 200


def test_recorded_incident():
    earlier = json.loads(Path("reports/incident.json").read_text())
    assert earlier["decision"] == "REVIEW"
    assert "low_upper_coverage" in earlier["regions"]["Gujarat"]["alerts"]
