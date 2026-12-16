import math
import random

import pytest

from ml_model import LogDistanceRegressor, compare_models, learning_curve, okumura_hata_path_loss


def synthetic_rows(n=80, exponent=2.5, seed=1):
    """Points around a source whose signal follows a known log-distance law."""
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        d = rng.uniform(5, 200)
        bearing = rng.uniform(0, 2 * math.pi)
        lat = 39.925 + d * math.cos(bearing) / 111_320
        lon = 32.837 + d * math.sin(bearing) / (111_320 * math.cos(math.radians(39.925)))
        rows.append((lat, lon, -35 - 10 * exponent * math.log10(d) + rng.gauss(0, 2)))
    return rows


def test_okumura_increases_with_distance():
    assert okumura_hata_path_loss(1.0, 900) > okumura_hata_path_loss(0.1, 900)


def test_log_distance_recovers_exponent():
    import numpy as np
    d_km = np.array([[d / 1000] for d in (1, 10, 100, 1000)])
    y = np.array([-40 - 10 * 3.0 * math.log10(d * 1000) for d in d_km.ravel()])
    fit = LogDistanceRegressor().fit(d_km, y).describe()
    assert fit["path_loss_exponent"] == pytest.approx(3.0, abs=1e-6)
    assert fit["signal_at_1m_dbm"] == pytest.approx(-40, abs=1e-6)


def test_compare_models_shape():
    r = compare_models(synthetic_rows(), 39.925, 32.837, 2437, 20)
    expected = {"random_forest", "linear_regression", "knn", "gradient_boosting",
                "log_distance", "okumura_hata"}
    assert set(r["model_rmse"]) == expected
    for scheme in ("random", "spatial"):
        ev = r["evaluation"][scheme]
        assert set(ev["model_rmse"]) == expected
        assert ev["best_model"] not in ("okumura_hata", "log_distance")
        assert ev["folds"] == 5
    assert r["log_distance_fit"]["path_loss_exponent"] == pytest.approx(2.5, abs=0.3)
    # On data that truly follows log-distance, the calibrated model is the one to beat.
    assert r["model_rmse"]["log_distance"] < r["model_rmse"]["okumura_hata"]
    assert len(r["points"]) == 80 and len(r["okumura_curve"]) == 30


def test_compare_needs_enough_points():
    with pytest.raises(ValueError):
        compare_models(synthetic_rows(5), 39.925, 32.837)


def test_learning_curve_shape():
    c = learning_curve(synthetic_rows(60), 39.925, 32.837, 2437, 20, repeats=1)
    assert c["sizes"][0] == 10 and c["sizes"] == sorted(c["sizes"])
    assert set(c["rmse"]) == {"random_forest", "linear_regression", "knn",
                              "gradient_boosting", "log_distance"}
    assert all(len(v) == len(c["sizes"]) for v in c["rmse"].values())
    with pytest.raises(ValueError):
        learning_curve(synthetic_rows(20), 39.925, 32.837)
