"""Signal-strength prediction: machine-learning models vs. the Okumura-Hata model.

Every model predicts the received signal (dBm) from the distance to the
reference point (the Wi-Fi source). The ML models are evaluated with
k-fold cross-validation, so every measurement is predicted by a model
that never saw it during training.

Okumura-Hata gives a path loss (dB); the predicted received power is
``tx_power_dbm - path_loss``. Note that Okumura-Hata was fitted for
150-1500 MHz and 1-20 km, so at Wi-Fi frequencies and distances of a few
hundred metres it is an extrapolation. That mismatch is part of what the
comparison shows.
"""

import math
import sys

import numpy as np
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import KFold, cross_val_predict
from sklearn.neighbors import KNeighborsRegressor

import config
import db

MIN_POINTS_FOR_MODEL = 10
MAX_PLOT_POINTS = 400


def okumura_hata_path_loss(distance_km, frequency_mhz, tx_height_m=30, rx_height_m=1.5):
    """Okumura-Hata path loss (urban, small/medium city), in dB."""
    distance_km = max(distance_km, 0.001)
    a_hre = ((1.1 * math.log10(frequency_mhz) - 0.7) * rx_height_m
             - (1.56 * math.log10(frequency_mhz) - 0.8))
    return (69.55 + 26.16 * math.log10(frequency_mhz)
            - 13.82 * math.log10(tx_height_m)
            - a_hre
            + (44.9 - 6.55 * math.log10(tx_height_m)) * math.log10(distance_km))


def haversine_distance(lat1, lon1, lat2, lon2):
    """Great-circle distance in km."""
    r = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def usable_rows(measurements):
    """(lat, lon, signal) tuples with a position and a signal value."""
    return [
        (m["latitude"], m["longitude"], m["signal_dbm"])
        for m in measurements
        if m["latitude"] is not None and m["longitude"] is not None and m["signal_dbm"] is not None
    ]


def build_features(rows, reference_lat, reference_lon):
    x = np.array([[haversine_distance(reference_lat, reference_lon, lat, lon)] for lat, lon, _ in rows])
    y = np.array([float(sig) for _, _, sig in rows])
    return x, y


def make_models():
    return {
        "random_forest": RandomForestRegressor(n_estimators=100, random_state=42),
        "linear_regression": LinearRegression(),
        "knn": KNeighborsRegressor(n_neighbors=5),
        "gradient_boosting": GradientBoostingRegressor(random_state=42),
    }


def _rmse(actual, predicted):
    return round(float(np.sqrt(np.mean((actual - predicted) ** 2))), 2)


def _mae(actual, predicted):
    return round(float(np.mean(np.abs(actual - predicted))), 2)


def compare_models(rows, reference_lat, reference_lon,
                   frequency_mhz=config.DEFAULT_FREQ_MHZ,
                   tx_power_dbm=config.DEFAULT_TX_POWER_DBM):
    """Compare the four ML models and Okumura-Hata on (lat, lon, signal) rows.

    Raises ValueError if there are fewer than MIN_POINTS_FOR_MODEL rows.
    """
    if len(rows) < MIN_POINTS_FOR_MODEL:
        raise ValueError(
            f"Not enough data yet: {len(rows)} points found, need at least {MIN_POINTS_FOR_MODEL}."
        )

    x, y = build_features(rows, reference_lat, reference_lon)
    folds = KFold(n_splits=min(5, len(y) // 2), shuffle=True, random_state=42)

    predictions = {name: cross_val_predict(model, x, y, cv=folds)
                   for name, model in make_models().items()}
    predictions["okumura_hata"] = np.array(
        [tx_power_dbm - okumura_hata_path_loss(d, frequency_mhz) for d in x.ravel()]
    )

    model_rmse = {name: _rmse(y, p) for name, p in predictions.items()}
    model_mae = {name: _mae(y, p) for name, p in predictions.items()}

    ml_names = [n for n in predictions if n != "okumura_hata"]
    best = min(ml_names, key=lambda n: model_rmse[n])
    ok_rmse = model_rmse["okumura_hata"]
    improvement = (ok_rmse - model_rmse[best]) / ok_rmse * 100 if ok_rmse else 0.0

    order = np.argsort(x.ravel())
    if len(order) > MAX_PLOT_POINTS:
        order = order[np.linspace(0, len(order) - 1, MAX_PLOT_POINTS).astype(int)]
    points = [{
        "distance_m": round(float(x[i, 0]) * 1000, 1),
        "actual": float(y[i]),
        "ml_prediction": round(float(predictions[best][i]), 2),
        "okumura_prediction": round(float(predictions["okumura_hata"][i]), 2),
    } for i in order]

    max_dist = max(float(x.max()), 0.01)
    curve = []
    for i in range(30):
        d = max_dist * (i + 1) / 30
        curve.append({
            "distance_m": round(d * 1000, 1),
            "okumura_prediction": round(tx_power_dbm - okumura_hata_path_loss(d, frequency_mhz), 2),
        })

    return {
        "reference": {"lat": reference_lat, "lon": reference_lon,
                      "frequency_mhz": frequency_mhz, "tx_power_dbm": tx_power_dbm},
        "data_points_used": len(rows),
        "cv_folds": folds.get_n_splits(),
        "model_rmse": model_rmse,
        "model_mae": model_mae,
        "best_model": best,
        "ml_rmse_db": model_rmse[best],
        "okumura_rmse_db": ok_rmse,
        "okumura_bias_db": round(float(np.mean(predictions["okumura_hata"] - y)), 2),
        "improvement_pct": round(improvement, 1),
        "points": points,
        "okumura_curve": curve,
    }


def main(argv=None):
    """Command-line report: python3 src/ml_model.py [session_id]"""
    argv = sys.argv[1:] if argv is None else argv
    session_id = int(argv[0]) if argv else None
    db.init_db()
    ref_lat, ref_lon = config.DEFAULT_REF_LAT, config.DEFAULT_REF_LON
    if session_id is not None:
        session = db.get_session(session_id)
        if session and session["ref_lat"] is not None:
            ref_lat, ref_lon = session["ref_lat"], session["ref_lon"]
    rows = usable_rows(db.fetch_measurements(session_id))
    try:
        result = compare_models(rows, ref_lat, ref_lon)
    except ValueError as exc:
        print(exc)
        return 1
    print(f"Points: {result['data_points_used']}  ({result['cv_folds']}-fold cross-validation)")
    for name, rmse in sorted(result["model_rmse"].items(), key=lambda kv: kv[1]):
        marker = "  <- best ML model" if name == result["best_model"] else ""
        print(f"  {name:18s} RMSE {rmse:6.2f} dB   MAE {result['model_mae'][name]:6.2f} dB{marker}")
    print(f"Improvement of best ML model over Okumura-Hata: {result['improvement_pct']:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
