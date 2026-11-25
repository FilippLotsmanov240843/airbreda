"""Luchtmeetnet NO2: fetch, filter and data-quality checks.

Pure functions (no database, no logging) so they can be unit-tested.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import requests

from airbreda.db import Reading

STATION_ID = "NL10240"   # Breda-Tilburgseweg, covers the four A27 sites near hectometre 63
API_URL = "https://api.luchtmeetnet.nl/open_api/stations/{station}/measurements"
STALE_HOURS = 3          # same value for 3+ consecutive hours = stale (brief, Day 2)


def fetch_page(station: str = STATION_ID, page: int = 1, timeout: float = 10.0,
               retries: int = 1) -> list[dict[str, Any]]:
    """Fetch one page of measurements (all components, newest first).

    Page 1 holds roughly the last 5 hours (5 components per hour), enough for the
    3-hour stale check. Timeout + one retry: a slow API must not hang the cron job.
    Raises requests.RequestException after the last attempt.
    """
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
    """Keep only NO2 items, oldest first. Items with a null value are KEPT, not dropped:
    a missing measurement is information (the station was down), and the brief requires
    null rows to be written with is_flagged = TRUE.
    """
    readings = [
        Reading(
            station_id=station,
            timestamp=datetime.fromisoformat(item["timestamp_measured"]),  # end of the hour, UTC
            component="NO2",
            value=None if item.get("value") is None else float(item["value"]),
        )
        for item in items
        if item.get("formula") == "NO2"
    ]
    return sorted(readings, key=lambda r: r.timestamp)


def flag_quality(readings: list[Reading], stale_hours: int = STALE_HOURS) -> list[tuple[Reading, str]]:
    """Mark null and stale readings (is_flagged = True) and return (reading, kind) per problem.

    null : value is missing.
    stale: the same non-null value for `stale_hours` or more consecutive hours. Every hour of
           such a run is flagged (from the 3rd identical hour on, the whole run is suspect).
    `readings` must be oldest first, one per hour, as filter_no2_readings returns them.
    """
    problems: list[tuple[Reading, str]] = []
    for r in readings:
        if r.value is None:
            r.is_flagged = True
            problems.append((r, "null"))

    run: list[Reading] = []
    for r in readings + [None]:  # sentinel closes the last run
        if (r is not None and r.value is not None and run and r.value == run[-1].value
                and r.timestamp - run[-1].timestamp == timedelta(hours=1)):
            run.append(r)
            continue
        if len(run) >= stale_hours:
            for s in run:
                s.is_flagged = True
                problems.append((s, "stale"))
        run = [r] if (r is not None and r.value is not None) else []
    return problems
