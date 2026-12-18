"""One trusted model per process. Restart after changing the release pointer."""

import json
import threading
import time
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from threadpoolctl import threadpool_limits

from . import registry
from .data import FEATURES, ONE, REGIONS, features
from .models import predict


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    region: str = Field(max_length=32, description="One of the eight names listed at /health")
    target: date = Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))
    history: dict[date, float] = Field(min_length=26, max_length=28)


class Response(BaseModel):
    region: str
    target: date
    available_through: date
    version: str
    model: str
    forecast_mw: float
    upper_mw: float
    imputed_days: int


@asynccontextmanager
async def lifespan(app):
    version, model, meta = registry.load()
    if meta["features"] != FEATURES:
        raise ValueError("Model requires a different feature schema")
    app.state.bundle = version, model, meta
    app.state.totals = {"requests": 0, "rejected": 0, "seconds": 0.0}
    app.state.lock = threading.Lock()
    with threadpool_limits(limits=1):
        yield


app = FastAPI(title="PeakCast India", version="1.0", lifespan=lifespan)


@app.middleware("http")
async def measure(request, call_next):
    if request.url.path != "/v1/forecast":
        return await call_next(request)
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        with app.state.lock:
            counters = app.state.totals
            counters["requests"] += 1
            counters["rejected"] += int(status >= 400)
            counters["seconds"] += time.perf_counter() - start


@app.get("/health")
def health():
    version, _, meta = app.state.bundle
    return dict(
        status="ready",
        model=meta["name"],
        version=version,
        regions=REGIONS,
        calibrated_through=meta["calibrated_through"],
    )


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    with app.state.lock:
        values = app.state.totals.copy()
    return "".join(
        f"# TYPE peakcast_{k}_total counter\npeakcast_{k}_total {v}\n" for k, v in values.items()
    )


@app.get("/", include_in_schema=False)
def example():
    return json.loads(Path("examples/request.json").read_text())


@app.get("/replay", include_in_schema=False)
def replay():
    return FileResponse("reports/replay.html", media_type="text/html")


@app.post("/v1/forecast", response_model=Response)
def forecast(request: Request):
    version, model, meta = app.state.bundle
    if request.target - 2 * ONE < date.fromisoformat(meta["calibrated_through"]):
        raise HTTPException(422, "Target predates the end of calibration plus the availability gap")
    try:
        x, scale = features(request.region, request.target, request.history)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    point = float(predict(model, np.array([x]), np.array([scale]))[0])
    upper = point + scale * meta["calibration"][request.region]
    return Response(
        region=request.region,
        target=request.target,
        available_through=request.target - 2 * ONE,
        model=meta["name"],
        version=version,
        forecast_mw=round(point, 2),
        upper_mw=round(upper, 2),
        imputed_days=28 - len(request.history),
    )
