from datetime import datetime, timezone
from pathlib import Path

from airbreda import ndw

FIX = Path(__file__).parent / "fixtures"
CONFIG = str(FIX / "ndw_config_sample.xml.gz")
MEAS = str(FIX / "ndw_measurements_sample.xml.gz")


def samples():
    cfg = ndw.parse_config(CONFIG)
    meas = ndw.parse_measurements(MEAS)
    return {label: ndw.aggregate(label, meas[sid], cfg[sid]) for label, sid in ndw.SITES.items()}


def test_only_the_four_sites_are_parsed():
    assert set(ndw.parse_config(CONFIG)) == set(ndw.SITES.values())
    assert set(ndw.parse_measurements(MEAS)) == set(ndw.SITES.values())


def test_indices_are_lanes_of_any_vehicle():
    cfg = ndw.parse_config(CONFIG)
    hrl = cfg[ndw.SITES["hrl"]]
    assert [(i, hrl[i].value_type, hrl[i].lane) for i in sorted(hrl)] == [
        (1, "trafficFlow", 1), (2, "trafficSpeed", 1), (3, "trafficFlow", 2), (4, "trafficSpeed", 2)]
    assert len(cfg[ndw.SITES["vwd"]]) == 2


def test_intensity_is_sum_of_lanes_and_speed_is_flow_weighted():
    s = samples()["hrl"]
    assert s.timestamp == datetime(2026, 11, 25, 20, 5, tzinfo=timezone.utc)
    assert s.intensity_veh_per_hr == 720
    assert s.speed_kmh == 113.5
    assert s.minus_one_lanes == []


def test_minus_one_lane_is_excluded_from_speed():
    s = samples()["hrr"]
    assert s.minus_one_lanes == [1]
    assert s.minus_one_with_traffic == []
    assert s.speed_kmh == 101.0
    assert s.intensity_veh_per_hr == 360


def test_all_lanes_minus_one_means_no_speed_row():
    s = samples()["vwa"]
    assert s.minus_one_lanes == [1, 2]
    assert s.speed_kmh is None
    rows = ndw.to_readings(s)
    assert [(r.component, r.value) for r in rows] == [("intensity", 0.0)]


def test_vehicle_class_indices_are_never_added_to_the_total():
    m = ndw.SiteMeasurement("x", datetime(2026, 1, 1, tzinfo=timezone.utc), {1: 100.0, 2: 30.0})
    index_map = {1: ndw.IndexInfo("trafficFlow", 1, "anyVehicle"), 2: ndw.IndexInfo("trafficFlow", 1, "lorry")}
    assert ndw.aggregate("x", m, index_map).intensity_veh_per_hr == 100.0


def test_csv_key_uses_measurement_time_and_csv_leaves_minus_one_speed_empty():
    ts = datetime(2026, 11, 25, 20, 5, tzinfo=timezone.utc)
    assert ndw.hour_key("vwa", ts) == "ndw/2026-11-25/20-vwa.csv"
    csv = ndw.hour_csv("vwa", [(ts, "intensity", 0.0)])
    assert csv.splitlines() == ["timestamp,site_id,intensity_veh_per_hr,speed_kmh",
                                "2026-11-25T20:05:00Z,vwa,0,"]


def test_csv_timestamps_are_always_utc():
    from datetime import timedelta
    cet = timezone(timedelta(hours=1))
    csv = ndw.hour_csv("hrl", [(datetime(2026, 11, 25, 21, 5, tzinfo=cet), "intensity", 720.0)])
    assert csv.splitlines()[1].startswith("2026-11-25T20:05:00Z,hrl,720,")
