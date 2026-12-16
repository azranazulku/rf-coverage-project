import math
import random

import pytest

from ml_model import compare_models, okumura_hata_path_loss


def synthetic_rows(n=80):
    rng = random.Random(1)
    rows = []
    for _ in range(n):
        d = rng.uniform(5, 200)
        lat = 39.925 + d / 111_320
        rows.append((lat, 32.837, -35 - 22 * math.log10(d) + rng.gauss(0, 2)))
    return rows


def test_okumura_increases_with_distance():
    assert okumura_hata_path_loss(1.0, 900) > okumura_hata_path_loss(0.1, 900)


def test_compare_models_shape():
    r = compare_models(synthetic_rows(), 39.925, 32.837, 2437, 20)
    assert set(r["model_rmse"]) == {"random_forest", "linear_regression", "knn",
                                    "gradient_boosting", "okumura_hata"}
    assert r["best_model"] != "okumura_hata"
    assert r["cv_folds"] == 5
    assert r["model_rmse"][r["best_model"]] < r["okumura_rmse_db"]
    assert len(r["points"]) == 80 and len(r["okumura_curve"]) == 30


def test_compare_needs_enough_points():
    with pytest.raises(ValueError):
        compare_models(synthetic_rows(5), 39.925, 32.837)
