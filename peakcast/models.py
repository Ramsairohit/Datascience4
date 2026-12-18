"""All models use the same time cutoffs and nonnegative output convention."""

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from .data import FEATURES, REGIONS

BASELINES = ("last_closed", "last_week", "blend")
PARAMS = {
    "ridge": dict(alpha=10.0),
    "boost": dict(
        loss="absolute_error",
        max_iter=120,
        learning_rate=0.07,
        max_leaf_nodes=15,
        min_samples_leaf=40,
        early_stopping=False,
        random_state=42,
    ),
}


def fit(name, x, scale, y):
    model = (Ridge if name == "ridge" else HistGradientBoostingRegressor)(**PARAMS[name])
    return model.fit(x, y / scale)


def predict(model, x, scale):
    if isinstance(model, str):
        last = x[:, FEATURES.index("lag_2_relative")]
        weekly = x[:, FEATURES.index("lag_7_relative")]
        relative = {"last_closed": last, "last_week": weekly, "blend": (last + weekly) / 2}[model]
    else:
        relative = model.predict(x)
    return np.maximum(0.0, relative * scale)


def score(y, pred):
    diff = pred - y
    return dict(
        n=len(y),
        wape_pct=float(100 * np.abs(diff).sum() / y.sum()),
        mae_mw=float(np.abs(diff).mean()),
        bias_mw=float(diff.mean()),
        p95_abs_mw=float(np.percentile(np.abs(diff), 95)),
    )


def by_region(y, pred, regions):
    return {r: score(y[regions == r], pred[regions == r]) for r in REGIONS}


def gate(candidate, baseline, slices, base_slices):
    gain = 1 - candidate["wape_pct"] / max(baseline["wape_pct"], 1e-9)
    failures = [r for r in REGIONS if slices[r]["wape_pct"] > 1.10 * base_slices[r]["wape_pct"]]
    return dict(
        approved=bool(gain >= 0.05 and not failures),
        relative_gain_pct=gain * 100,
        regressed_regions=failures,
        min_gain_pct=5,
        max_region_regression_pct=10,
    )


def calibrate(y, pred, scale, regions):
    residual = (y - pred) / scale
    return {
        r: max(0.0, float(np.quantile(residual[regions == r], 0.90, method="higher"))) for r in REGIONS
    }
