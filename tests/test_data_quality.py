from datetime import datetime, timezone

from airbreda import ndw
from airbreda.air import filter_no2_readings, flag_quality


def test_luchtmeetnet_null_is_flagged_not_dropped():
    items = [{"value": None, "timestamp_measured": "2026-11-25T10:00:00+00:00", "formula": "NO2"}]
    readings = filter_no2_readings(items)
    problems = flag_quality(readings)
    assert len(readings) == 1
    assert readings[0].is_flagged is True
    assert [kind for _, kind in problems] == ["null"]


def test_luchtmeetnet_stale_is_flagged_not_dropped():
    items = [{"value": 21.0, "timestamp_measured": f"2026-11-25T{h:02d}:00:00+00:00", "formula": "NO2"}
             for h in (8, 9, 10)]
    readings = filter_no2_readings(items)
    flag_quality(readings)
    assert len(readings) == 3 and all(r.is_flagged for r in readings)


ONE_LANE = {1: ndw.IndexInfo("trafficFlow", 1, "anyVehicle"), 2: ndw.IndexInfo("trafficSpeed", 1, "anyVehicle")}
TS = datetime(2026, 11, 25, 3, 0, tzinfo=timezone.utc)


def test_ndw_speed_minus_one_on_empty_lane_is_not_written_and_not_counted():
    sample = ndw.aggregate("vwa", ndw.SiteMeasurement("vwa", TS, {1: 0.0, 2: -1.0}), ONE_LANE)
    assert "speed" not in [r.component for r in ndw.to_readings(sample)]
    assert sample.minus_one_lanes == [1]
    assert sample.minus_one_with_traffic == []


def test_ndw_speed_minus_one_with_traffic_is_not_written_and_is_counted():
    sample = ndw.aggregate("vwd", ndw.SiteMeasurement("vwd", TS, {1: 240.0, 2: -1.0}), ONE_LANE)
    assert "speed" not in [r.component for r in ndw.to_readings(sample)]
    assert sample.intensity_veh_per_hr == 240.0
    assert sample.minus_one_with_traffic == [1]
