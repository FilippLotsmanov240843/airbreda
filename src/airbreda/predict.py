from __future__ import annotations

import math
import os
import pickle
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_MODEL_PATH = "model.pkl"


@lru_cache(maxsize=1)
def load_bundle(path: str | None = None) -> dict[str, Any]:
    model_path = Path(path or os.environ.get("MODEL_PATH", DEFAULT_MODEL_PATH))
    with model_path.open("rb") as fh:
        return pickle.load(fh)


def exceedance_risk(no2_ug_m3: float, threshold: float, steepness: float) -> float:
    return 1.0 / (1.0 + math.exp(-steepness * (no2_ug_m3 - threshold)))


def predict(total_intensity_veh_per_hr: float, hour_of_day: int,
            bundle: dict[str, Any] | None = None) -> dict[str, float]:
    bundle = bundle or load_bundle()
    raw = float(bundle["model"].predict([[float(total_intensity_veh_per_hr), float(hour_of_day)]])[0])
    no2 = max(0.0, raw)
    risk = exceedance_risk(no2, bundle["threshold_ug_m3"], bundle["steepness"])
    return {"no2_ug_m3_predicted": round(no2, 2), "no2_exceedance_risk": round(risk, 4)}
