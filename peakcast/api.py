"""One trusted model per process. Restart after changing the release pointer."""

import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from threadpoolctl import threadpool_limits

from . import registry
from .data import FEATURES, ONE, REGIONS, features
from .models import predict


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    region: str = Field(max_length=32, description="One of the eight names listed at /health")
    target: date = Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))
    history: dict[date, float] = Field(min_length=26, max_length=28)

    @field_validator("target", "history", mode="before")
    @classmethod
    def canonical_dates_and_values(cls, value, info):
        if info.field_name == "target":
            dates = [value]
        else:
            if not isinstance(value, dict) or any(
                type(v) not in (int, float) or not 1 <= v <= 100000 for v in value.values()
            ):
                raise ValueError("Expected numeric MW readings from 1 through 100000")
            dates = value.keys()
        for d in dates:
            if not isinstance(d, str) or str(date.fromisoformat(d)) != d:
                raise ValueError("Dates must use YYYY-MM-DD")
        return value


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
    app.state.totals = {"requests": 0, "rejected": 0, "seconds": 0.0, "server_errors": 0}
    app.state.arrivals = deque()
    app.state.budget = int(os.getenv("PEAKCAST_REQUESTS_PER_MINUTE", "120"))
    app.state.key = os.getenv("PEAKCAST_API_KEY")
    if app.state.budget < 1 or (app.state.key is not None and len(app.state.key) < 24):
        raise ValueError(
            "Request budget must be positive. Configured API keys require at least 24 characters."
        )
    app.state.lock = threading.Lock()
    with threadpool_limits(limits=1):
        yield


app = FastAPI(title="PeakCast India", version="1.1", lifespan=lifespan, redirect_slashes=False)
LOG = logging.getLogger("uvicorn.error")


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    # Never reflect client payloads (including NaN or invalid bytes) in public errors.
    return JSONResponse(
        {"detail": "Expected a region, YYYY-MM-DD target and 26–28 dated numeric MW values."}, 422
    )


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


async def validate_http(request):
    if request.url.path in {"/v1/forecast", "/metrics"} and app.state.key is not None:
        expected = "Bearer " + app.state.key
        if not secrets.compare_digest(
            request.headers.get("authorization", "").encode(), expected.encode()
        ):
            return JSONResponse(
                {"detail": "Authentication required"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )
    if request.method != "POST" or request.url.path != "/v1/forecast":
        return None
    now = time.monotonic()
    with app.state.lock:
        window = app.state.arrivals
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= app.state.budget:
            return JSONResponse(
                {"detail": "Forecast request limit reached"}, 429, headers={"Retry-After": "60"}
            )
        window.append(now)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return JSONResponse({"detail": "Use application/json"}, 415)
    length = request.headers.get("content-length", "")
    if "transfer-encoding" in request.headers or not length.isascii() or not length.isdigit():
        return JSONResponse({"detail": "A fixed Content-Length is required"}, 411)
    if len(length) > 5 or int(length) > 8192:
        return JSONResponse({"detail": "Maximum body size is 8192 bytes"}, 413)
    try:
        json.loads(await request.body(), object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        return JSONResponse({"detail": "Use valid JSON with unique keys"}, 400)
    return None


@app.middleware("http")
async def measure(request, call_next):
    is_forecast = request.url.path == "/v1/forecast"
    request_id = uuid4().hex
    start = time.perf_counter()
    status = 500
    try:
        response = await validate_http(request)
        if response is None:
            response = await call_next(request)
        response.headers.update(
            {
                "X-Request-ID": request_id,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            }
        )
        status = response.status_code
        return response
    finally:
        if is_forecast:
            elapsed = time.perf_counter() - start
            with app.state.lock:
                counters = app.state.totals
                counters["requests"] += 1
                counters["rejected"] += int(400 <= status < 500)
                counters["server_errors"] += int(status >= 500)
                counters["seconds"] += elapsed
            LOG.info(
                json.dumps(
                    dict(
                        event="forecast",
                        request_id=request_id,
                        status=status,
                        ms=round(elapsed * 1000, 2),
                        version=app.state.bundle[0],
                    )
                )
            )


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
