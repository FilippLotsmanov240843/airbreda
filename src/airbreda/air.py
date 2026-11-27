from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import requests

from airbreda.db import Reading

STATION_ID = "NL10240"
API_URL = "https://api.luchtmeetnet.nl/open_api/stations/{station}/measurements"
STALE_HOURS = 3


def fetch_page(
    station: str = STATION_ID, page: int = 1, timeout: float = 10.0, retries: int = 1
) -> list[dict[str, Any]]:
    url = API_URL.format(station=station)
    last_error: Exception | None = None
    for _ in range(retries + 1):
        try:
            resp = requests.get(url, params={"page": page}, timeout=timeout)
            resp.raise_for_status()
            return resp.json()["data"]
        except (requests.RequestException, KeyError, ValueError) as exc:
            last_error = exc
    raise requests.RequestException(f"Luchtmeetnet fetch failed: {last_error}")


def filter_no2_readings(items: list[dict[str, Any]], station: str = STATION_ID) -> list[Reading]:
    readings = [
        Reading(
            station_id=station,
            timestamp=datetime.fromisoformat(item["timestamp_measured"]),
            component="NO2",
            value=None if item.get("value") is None else float(item["value"]),
        )
        for item in items
        if item.get("formula") == "NO2"
    ]
    return sorted(readings, key=lambda r: r.timestamp)


def flag_quality(readings: list[Reading], stale_hours: int = STALE_HOURS) -> list[tuple[Reading, str]]:
    problems: list[tuple[Reading, str]] = []
    for r in readings:
        if r.value is None:
            r.is_flagged = True
            problems.append((r, "null"))

    run: list[Reading] = []
    for r in readings + [None]:
        if (
            r is not None
            and r.value is not None
            and run
            and r.value == run[-1].value
            and r.timestamp - run[-1].timestamp == timedelta(hours=1)
        ):
            run.append(r)
            continue
        if len(run) >= stale_hours:
            for s in run:
                s.is_flagged = True
                problems.append((s, "stale"))
        run = [r] if (r is not None and r.value is not None) else []
    return problems
