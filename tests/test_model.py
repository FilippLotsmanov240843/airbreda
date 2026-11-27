from datetime import datetime, timezone
from pathlib import Path

import pytest

from airbreda.features import hour_of_day, site_means, total_intensity
from airbreda.predict import exceedance_risk, load_bundle, predict

MODEL = Path(__file__).resolve().parent.parent / "model.pkl"


@pytest.fixture(scope="module")
def bundle():
    if not MODEL.exists():
        pytest.fail(f"model.pkl not found at {MODEL}; run scripts/train_model.py first")
    return load_bundle(str(MODEL))


def test_model_loads_with_expected_features(bundle):
    assert bundle["features"] == ["total_intensity_veh_per_hr", "hour_of_day"]
    assert hasattr(bundle["model"], "predict")


@pytest.mark.parametrize("total", [0, 500, 2000, 4000, 7000])
@pytest.mark.parametrize("hour", [3, 8, 13, 17, 22])
def test_prediction_is_plausible_and_risk_is_a_probability(bundle, total, hour):
    out = predict(total, hour, bundle)
    assert 0 <= out["no2_ug_m3_predicted"] <= 200
    assert 0 <= out["no2_exceedance_risk"] <= 1


def test_risk_is_half_at_threshold_and_increases():
    assert exceedance_risk(25.0, 25.0, 0.2) == pytest.approx(0.5)
    assert exceedance_risk(15.0, 25.0, 0.2) < exceedance_risk(35.0, 25.0, 0.2)


def test_hour_of_day_uses_amsterdam_time_of_window_start():
    assert hour_of_day(datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc)) == 8
    assert hour_of_day(datetime(2026, 7, 1, 8, 0, tzinfo=timezone.utc)) == 9


def test_site_means_use_the_hour_before_window_end_and_total_needs_all_sites():
    end = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    samples = [("hrl", datetime(2026, 11, 27, 11, 5, tzinfo=timezone.utc), 1000.0),
               ("hrl", datetime(2026, 11, 27, 11, 55, tzinfo=timezone.utc), 2000.0),
               ("hrl", datetime(2026, 11, 27, 10, 55, tzinfo=timezone.utc), 9999.0),
               ("hrr", datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc), 500.0)]
    means = site_means(samples, end)
    assert means == {"hrl": 1500.0, "hrr": 500.0}
    assert total_intensity(means) is None
    assert total_intensity({"hrl": 1.0, "hrr": 2.0, "vwd": 3.0, "vwa": 4.0}) == 10.0
