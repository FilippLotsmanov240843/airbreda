from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

SITE_LABELS = ("hrl", "hrr", "vwd", "vwa")
WINDOW = timedelta(hours=1)
LOCAL_TZ = ZoneInfo("Europe/Amsterdam")
MIN_SAMPLES_PER_SITE = 6
FEATURES = ("total_intensity_veh_per_hr", "hour_of_day")


def hour_of_day(window_end: datetime) -> int:
    return (window_end - WINDOW).astimezone(LOCAL_TZ).hour


def site_means(
    samples: Iterable[tuple[str, datetime, float | None]], window_end: datetime, min_samples: int = 1
) -> dict[str, float]:
    start = window_end - WINDOW
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for label, ts, value in samples:
        if value is None or not (start < ts <= window_end):
            continue
        sums[label] = sums.get(label, 0.0) + value
        counts[label] = counts.get(label, 0) + 1
    return {label: sums[label] / counts[label] for label in sums if counts[label] >= min_samples}


def total_intensity(means: dict[str, float]) -> float | None:
    if any(label not in means for label in SITE_LABELS):
        return None
    return sum(means[label] for label in SITE_LABELS)
