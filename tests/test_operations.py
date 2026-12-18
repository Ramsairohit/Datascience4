import json
import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from peakcast import registry
from peakcast.api import app
from peakcast.data import FEATURES, ONE, REGIONS, history_dates
from peakcast.models import gate
from peakcast.monitor import check, ingest


@pytest.fixture()
def staged(tmp_path):
    def create(role, name, error):
        return registry.save(
            name,
            dict(
                name=name,
                role=role,
                features=FEATURES,
                calibration=dict.fromkeys(REGIONS, 0.1),
                calibrated_through="2023-06-29",
                validation_wape=error,
                evaluation_id="same",
                gate={"approved": True},
            ),
            tmp_path,
        )

    versions = {
        "baseline": create("baseline", "blend", 5.0),
        "candidate": create("candidate", "last_closed", 4.0),
    }
    registry.write_json(tmp_path / "pending.json", versions)
    registry.switch("bootstrap", tmp_path)
    return tmp_path, versions


def test_promote_rollback(staged):
    root, versions = staged
    assert registry.switch("promote", root) == versions["candidate"]
    assert registry.switch("promote", root) == versions["candidate"]
    assert registry.switch("rollback", root) == versions["baseline"]
    assert len(registry.state(root)["events"]) == 3


def test_gate_blocks_regional_harm():
    base = dict.fromkeys(REGIONS, {"wape_pct": 5.0})
    candidate = {**base, "Delhi": {"wape_pct": 5.6}}
    decision = gate({"wape_pct": 3.0}, {"wape_pct": 5.0}, candidate, base)
    assert not decision["approved"]
    assert decision["regressed_regions"] == ["Delhi"]


def test_insufficient_gain():
    scores = dict.fromkeys(REGIONS, {"wape_pct": 5.0})
    assert not gate({"wape_pct": 4.9}, {"wape_pct": 5.0}, scores, scores)["approved"]


def test_failed_gate_preserves_pointer(staged):
    root, versions = staged
    versions["candidate"] = registry.save("blend", {"gate": {"approved": False}}, root)
    registry.write_json(root / "pending.json", versions)
    with pytest.raises(ValueError, match="gate"):
        registry.switch("promote", root)
    assert registry.state(root)["active"] == versions["baseline"]


def test_artifact_corruption(staged):
    root, versions = staged
    (root / versions["baseline"] / "model.joblib").write_bytes(b"broken")
    with pytest.raises(ValueError, match="integrity"):
        registry.load(root=root)


def test_service(staged, monkeypatch):
    root, versions = staged
    original = registry.load
    monkeypatch.setattr(registry, "load", lambda: original(root=root))
    target = date(2024, 1, 1)
    request = dict(
        region="Delhi", target=str(target), history={str(d): 100 for d in history_dates(target)}
    )
    with TestClient(app) as client:
        assert client.get("/health").json()["version"] == versions["baseline"]
        res = client.post("/v1/forecast", json=request).json()
        assert res["forecast_mw"] == 100 and res["upper_mw"] == 110
        for field in ({"region": "Unknown"}, {"target": "2022-01-01"}, {"actual": 123}):
            assert client.post("/v1/forecast", json={**request, **field}).status_code == 422
        assert "peakcast_rejected_total 3" in client.get("/metrics").text


def test_labels_arrive_later_and_retries_are_safe():
    conn = sqlite3.connect(":memory:")
    end = date(2024, 4, 28)
    series = {end - i * ONE: [100] * len(REGIONS) for i in range(28)}
    rows = [
        dict(target=str(d), region=r, forecast=75, upper=90, baseline=95)
        for d in series
        for r in REGIONS
    ]
    for _ in range(2):
        ingest(conn, "v1", rows, series, end + ONE)
    out = check(conn, "v1", end + ONE)
    assert out["decision"] == "REVIEW"
    assert out["regions"]["Delhi"]["n"] == 28
    assert out["regions"]["Delhi"]["alerts"] == ["worse_than_baseline", "low_upper_coverage"]
    assert check(conn, "v1", end)["regions"]["Delhi"]["n"] == 27
    assert check(conn, "older", end)["regions"]["Delhi"]["alerts"] == ["incomplete_labels"]
    conn.close()


@pytest.fixture()
def secured_test_app(staged, monkeypatch):
    root, _ = staged
    original = registry.load
    monkeypatch.setattr(registry, "load", lambda: original(root=root))
    monkeypatch.delenv("PEAKCAST_API_KEY", raising=False)
    monkeypatch.setenv("PEAKCAST_REQUESTS_PER_MINUTE", "120")
    return app


@pytest.mark.parametrize("reading", [True, "96", 0.5, -55, 100001])
def test_invalid_readings_not_echoed(secured_test_app, reading):
    with TestClient(secured_test_app) as client:
        sample = client.get("/").json()
        sample["history"][next(iter(sample["history"]))] = reading
        res = client.post("/v1/forecast", json=sample)
        assert res.status_code == 422 and "Maharashtra" not in res.text
        assert res.headers["cache-control"] == "no-store" and len(res.headers["x-request-id"]) == 32


def test_http_boundaries(secured_test_app):
    with TestClient(secured_test_app) as client:
        url = "/v1/forecast"
        assert client.post(url, content="text").status_code == 415
        assert client.post(url, json={"large": "x" * 8300}).status_code == 413
        hdr = {"content-type": "application/json"}
        assert client.post(url, content='{"a":0,"a":1}', headers=hdr).status_code == 400
        assert client.post(url, content='{"region":NaN}', headers=hdr).status_code == 422
        assert (
            client.post(url, content="{}", headers={**hdr, "transfer-encoding": "chunked"}).status_code
            == 411
        )


def test_request_budget(secured_test_app, monkeypatch):
    monkeypatch.setenv("PEAKCAST_REQUESTS_PER_MINUTE", "1")
    with TestClient(secured_test_app) as client:
        sample = client.get("/").json()
        assert client.post("/v1/forecast", json=sample).status_code == 200
        assert client.post("/v1/forecast", json=sample).status_code == 429
        assert client.get("/health").status_code == 200


def test_private_mode(secured_test_app, monkeypatch):
    import secrets

    token = secrets.token_urlsafe(32)
    monkeypatch.setenv("PEAKCAST_API_KEY", token)
    with TestClient(secured_test_app) as client:
        sample = client.get("/").json()
        assert client.post("/v1/forecast", json=sample).status_code == 401
        assert client.get("/metrics").status_code == 401
        hdr = {"Authorization": "Bearer " + token}
        assert client.post("/v1/forecast", json=sample, headers=hdr).status_code == 200
        assert client.get("/metrics", headers=hdr).status_code == 200
        assert client.get("/health").status_code == 200


def test_frozen_scorecard():
    with open("reports/evaluation.json") as f:
        report = json.load(f)
    assert report["gate"]["approved"]
    assert report["test"][report["candidate"]]["n"] == 2424
    assert all(f["train_end"] < str(f["year"]) + "-01-01" for f in report["folds"])
