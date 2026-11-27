from __future__ import annotations

import csv
import json
import pickle
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import sklearn
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score

from airbreda.features import FEATURES

THRESHOLD_UG_M3 = 25.0
STEEPNESS = 0.2
TEST_FRACTION = 0.25


def load(path: Path) -> tuple[np.ndarray, np.ndarray, list[str]]:
    with path.open(encoding="utf-8") as fh:
        rows = sorted(csv.DictReader(fh), key=lambda r: r["timestamp_utc"])
    x = np.array([[float(r[f]) for f in FEATURES] for r in rows])
    y = np.array([float(r["no2_ug_m3"]) for r in rows])
    return x, y, [r["timestamp_utc"] for r in rows]


def main(argv: list[str]) -> int:
    data = Path(argv[1] if len(argv) > 1 else "training_data.csv")
    out = Path(argv[2] if len(argv) > 2 else "model.pkl")
    x, y, stamps = load(data)
    n = len(y)
    if n < 10:
        print(json.dumps({"error": "too few rows", "rows": n}))
        return 1

    split = int(n * (1 - TEST_FRACTION))
    holdout = LinearRegression().fit(x[:split], y[:split])
    pred = holdout.predict(x[split:])
    baseline = np.full_like(y[split:], y[:split].mean())

    model = LinearRegression().fit(x, y)
    in_sample = model.predict(x)
    metrics = {
        "rows": n,
        "train_rows": split,
        "test_rows": n - split,
        "period": [stamps[0], stamps[-1]],
        "holdout_r2": round(float(r2_score(y[split:], pred)), 3),
        "holdout_mae": round(float(mean_absolute_error(y[split:], pred)), 2),
        "baseline_mae_train_mean": round(float(mean_absolute_error(y[split:], baseline)), 2),
        "in_sample_r2": round(float(r2_score(y, in_sample)), 3),
        "in_sample_mae": round(float(mean_absolute_error(y, in_sample)), 2),
        "coef_total_intensity_per_1000_veh": round(float(model.coef_[0]) * 1000, 3),
        "coef_hour_of_day": round(float(model.coef_[1]), 3),
        "intercept": round(float(model.intercept_), 2),
        "no2_mean": round(float(y.mean()), 2),
        "no2_min": float(y.min()),
        "no2_max": float(y.max()),
        "share_above_threshold": round(float((y > THRESHOLD_UG_M3).mean()), 3),
    }
    bundle = {
        "model": model,
        "features": list(FEATURES),
        "threshold_ug_m3": THRESHOLD_UG_M3,
        "steepness": STEEPNESS,
        "sklearn_version": sklearn.__version__,
        "trained_at": datetime.now(UTC).isoformat(),
        "metrics": metrics,
    }
    with out.open("wb") as fh:
        pickle.dump(bundle, fh)
    print(json.dumps({"model_path": str(out), "sklearn_version": sklearn.__version__, **metrics}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
