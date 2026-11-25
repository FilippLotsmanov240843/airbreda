"""Unit tests for the Luchtmeetnet parsing and data-quality rules (no network, no database).

Run:  python -m pytest -q
"""
from datetime import datetime, timezone

from airbreda.air import filter_no2_readings, flag_quality


def item(hour: int, formula: str, value):
    ts = datetime(2026, 11, 25, hour, tzinfo=timezone.utc).isoformat()
    return {"value": value, "timestamp_measured": ts, "formula": formula}


def test_keeps_only_no2_and_keeps_null_rows():
    items = [item(13, "NO2", 15.3), item(13, "PM10", 14.7), item(12, "NO2", None), item(12, "NOx", 25.9)]
    readings = filter_no2_readings(items)
    assert [r.component for r in readings] == ["NO2", "NO2"]
    assert readings[0].value is None          # null NO2 kept, not dropped
    assert readings[0].timestamp.hour == 12   # sorted oldest first


def test_null_is_flagged():
    readings = filter_no2_readings([item(10, "NO2", 20.0), item(11, "NO2", None)])
    problems = flag_quality(readings)
    assert [(p[0].timestamp.hour, p[1]) for p in problems] == [(11, "null")]
    assert readings[1].is_flagged and not readings[0].is_flagged


def test_three_identical_hours_are_stale():
    readings = filter_no2_readings([item(h, "NO2", 18.5) for h in (9, 10, 11)] + [item(12, "NO2", 19.0)])
    problems = flag_quality(readings)
    assert sorted(p[0].timestamp.hour for p in problems if p[1] == "stale") == [9, 10, 11]
    assert not readings[-1].is_flagged


def test_two_identical_hours_are_not_stale():
    readings = filter_no2_readings([item(9, "NO2", 18.5), item(10, "NO2", 18.5), item(11, "NO2", 20.0)])
    assert flag_quality(readings) == []
    assert not any(r.is_flagged for r in readings)


def test_null_breaks_a_stale_run():
    readings = filter_no2_readings([item(9, "NO2", 18.5), item(10, "NO2", None), item(11, "NO2", 18.5)])
    kinds = [p[1] for p in flag_quality(readings)]
    assert kinds == ["null"]


def test_identical_values_across_a_gap_are_not_stale():
    # 09, 10 and 13 have the same value but 11-12 are missing: not 3 consecutive hours
    readings = filter_no2_readings([item(9, "NO2", 18.5), item(10, "NO2", 18.5), item(13, "NO2", 18.5)])
    assert flag_quality(readings) == []
