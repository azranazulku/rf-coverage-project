"""Signal-strength prediction: is machine learning's advantage real?

Every model predicts the received signal (dBm) from the distance to the
reference point (the Wi-Fi source). Three kinds of predictor are compared:

* Fixed formulas, not tuned to the data: Okumura-Hata (fitted for
  150-1500 MHz and 1-20 km, so at Wi-Fi frequencies and a few hundred metres
  it is an extrapolation), its extension COST-231 Hata (up to 2 GHz) and
  free-space path loss (FSPL, the physical best case with no obstacles).
* Log-distance - the same physics, but its two parameters (signal at 1 m and
  path-loss slope) are fitted to the measurements. This is the fair baseline:
  an ML model should beat a calibrated physical model, not just an
  untuned one.
* Four machine-learning regressors (Random Forest, Linear Regression, k-NN,
  Gradient Boosting).

Two evaluation schemes are reported side by side:

* random k-fold cross-validation, and
* spatial cross-validation: points are grouped into spatial clusters and a
  whole cluster is held out at a time. Neighbouring measurements are
  similar, so random folds let a model "see" almost the same point during
  training and can make it look better than it is.

``learning_curve`` answers "how many measurements are enough?" by training on
growing subsets and testing on held-out spatial clusters.
"""

import math
import sys

import numpy as np
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.cluster import KMeans
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import GroupKFold, KFold, cross_val_predict
from sklearn.neighbors import KNeighborsRegressor

import config
import db

MIN_POINTS_FOR_MODEL = 10
MIN_POINTS_FOR_CURVE = 30
MAX_PLOT_POINTS = 400
MAX_FOLDS = 5
CURVE_SIZES = (10, 20, 30, 50, 75, 100, 150, 200, 300, 500, 750, 1000)

ML_MODELS = ("random_forest", "linear_regression", "knn", "gradient_boosting")


# --- physics -------------------------------------------------------------------

def okumura_hata_path_loss(distance_km, frequency_mhz, tx_height_m=30, rx_height_m=1.5):
    """Okumura-Hata path loss (urban, small/medium city), in dB."""
    distance_km = max(distance_km, 0.001)
    a_hre = ((1.1 * math.log10(frequency_mhz) - 0.7) * rx_height_m
             - (1.56 * math.log10(frequency_mhz) - 0.8))
    return (69.55 + 26.16 * math.log10(frequency_mhz)
            - 13.82 * math.log10(tx_height_m)
            - a_hre
            + (44.9 - 6.55 * math.log10(tx_height_m)) * math.log10(distance_km))


def cost231_hata_path_loss(distance_km, frequency_mhz, tx_height_m=30, rx_height_m=1.5, c_m=0):
    """COST-231 Hata path loss in dB (extension of Okumura-Hata to 1500-2000 MHz).

    c_m = 0 for medium cities and suburbs, 3 for metropolitan centres.
    """
    distance_km = max(distance_km, 0.001)
    log_f = math.log10(frequency_mhz)
    a_hre = (1.1 * log_f - 0.7) * rx_height_m - (1.56 * log_f - 0.8)
    return (46.3 + 33.9 * log_f - 13.82 * math.log10(tx_height_m) - a_hre
            + (44.9 - 6.55 * math.log10(tx_height_m)) * math.log10(distance_km) + c_m)


def free_space_path_loss(distance_km, frequency_mhz):
    """Free-space path loss in dB: the loss with nothing in the way (Friis)."""
    distance_m = max(distance_km * 1000, 1.0)
    return 20 * math.log10(distance_m) + 20 * math.log10(frequency_mhz) - 27.55


FIXED_MODELS = {
    "okumura_hata": okumura_hata_path_loss,
    "cost231_hata": cost231_hata_path_loss,
    "fspl": free_space_path_loss,
}


def fixed_predictions(x, frequency_mhz, tx_power_dbm):
    """Received power predicted by each fixed formula for distances x (km)."""
    return {name: np.array([tx_power_dbm - loss(d, frequency_mhz) for d in x.ravel()])
            for name, loss in FIXED_MODELS.items()}


def haversine_distance(lat1, lon1, lat2, lon2):
    """Great-circle distance in km."""
    r = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


class LogDistanceRegressor(BaseEstimator, RegressorMixin):
    """Calibrated log-distance model: signal = A + B * log10(distance in metres).

    B = -10 * n, where n is the path-loss exponent (about 2 in free space,
    2.7-3.5 in urban areas, 4-6 indoors through walls).
    """

    def fit(self, x, y):
        self.model_ = LinearRegression().fit(self._log_d(x), y)
        return self

    def predict(self, x):
        return self.model_.predict(self._log_d(x))

    @staticmethod
    def _log_d(x):
        metres = np.maximum(np.asarray(x, dtype=float) * 1000, 1.0)
        return np.log10(metres).reshape(-1, 1)

    def describe(self):
        slope = float(self.model_.coef_[0])
        return {
            "signal_at_1m_dbm": round(float(self.model_.intercept_), 2),
            "slope_db_per_decade": round(slope, 2),
            "path_loss_exponent": round(-slope / 10, 2),
        }


# --- data --------------------------------------------------------------------------

def usable_rows(measurements):
    """(lat, lon, signal) tuples with a position and a signal value."""
    return [
        (m["latitude"], m["longitude"], m["signal_dbm"])
        for m in measurements
        if m["latitude"] is not None and m["longitude"] is not None and m["signal_dbm"] is not None
    ]


def quality_filter(measurements, max_hdop=None, min_satellites=None):
    """Drop points whose GPS position is weak. Returns (kept, number_excluded).

    Points that do not report HDOP or satellites (older data) are kept.
    """
    max_hdop = config.MAX_HDOP if max_hdop is None else max_hdop
    min_satellites = config.MIN_SATELLITES if min_satellites is None else min_satellites
    kept = [m for m in measurements
            if (m.get("hdop") is None or m["hdop"] <= max_hdop)
            and (m.get("satellites") is None or m["satellites"] >= min_satellites)]
    return kept, len(measurements) - len(kept)


def build_features(rows, reference_lat, reference_lon):
    x = np.array([[haversine_distance(reference_lat, reference_lon, lat, lon)] for lat, lon, _ in rows])
    y = np.array([float(sig) for _, _, sig in rows])
    return x, y


def spatial_groups(rows, n_groups):
    """Cluster the measurement positions into n_groups spatial blocks."""
    lat0 = float(np.mean([r[0] for r in rows]))
    xy = np.array([[(lon * math.cos(math.radians(lat0))) * 111_320, lat * 111_320] for lat, lon, _ in rows])
    return KMeans(n_clusters=n_groups, n_init=10, random_state=42).fit_predict(xy)


def make_models():
    return {
        "random_forest": RandomForestRegressor(n_estimators=100, random_state=42),
        "linear_regression": LinearRegression(),
        "knn": KNeighborsRegressor(n_neighbors=5),
        "gradient_boosting": GradientBoostingRegressor(random_state=42),
        "log_distance": LogDistanceRegressor(),
    }


def _rmse(actual, predicted):
    return round(float(np.sqrt(np.mean((actual - predicted) ** 2))), 2)


def _mae(actual, predicted):
    return round(float(np.mean(np.abs(actual - predicted))), 2)


def _pct_better(reference, value):
    return round((reference - value) / reference * 100, 1) if reference else 0.0


def _evaluate(x, y, fixed, cv, groups=None):
    preds = {name: cross_val_predict(model, x, y, cv=cv, groups=groups)
             for name, model in make_models().items()}
    preds.update(fixed)
    rmse = {name: _rmse(y, p) for name, p in preds.items()}
    best = min(ML_MODELS, key=lambda n: rmse[n])
    return preds, {
        "folds": cv.get_n_splits(),
        "model_rmse": rmse,
        "model_mae": {name: _mae(y, p) for name, p in preds.items()},
        "best_model": best,
        "improvement_vs_okumura_pct": _pct_better(rmse["okumura_hata"], rmse[best]),
        "improvement_vs_log_distance_pct": _pct_better(rmse["log_distance"], rmse[best]),
    }


# --- main comparison ----------------------------------------------------------------

def compare_models(rows, reference_lat, reference_lon,
                   frequency_mhz=config.DEFAULT_FREQ_MHZ,
                   tx_power_dbm=config.DEFAULT_TX_POWER_DBM):
    """Compare ML models, a calibrated log-distance model and Okumura-Hata.

    Raises ValueError if there are fewer than MIN_POINTS_FOR_MODEL rows.
    """
    if len(rows) < MIN_POINTS_FOR_MODEL:
        raise ValueError(
            f"Not enough data yet: {len(rows)} points found, need at least {MIN_POINTS_FOR_MODEL}."
        )

    x, y = build_features(rows, reference_lat, reference_lon)
    k = min(MAX_FOLDS, len(y) // 2)
    fixed = fixed_predictions(x, frequency_mhz, tx_power_dbm)
    okumura = fixed["okumura_hata"]

    preds, random_cv = _evaluate(x, y, fixed, KFold(n_splits=k, shuffle=True, random_state=42))
    _, spatial_cv = _evaluate(x, y, fixed, GroupKFold(n_splits=k), groups=spatial_groups(rows, k))

    log_fit = LogDistanceRegressor().fit(x, y)
    best = random_cv["best_model"]

    order = np.argsort(x.ravel())
    if len(order) > MAX_PLOT_POINTS:
        order = order[np.linspace(0, len(order) - 1, MAX_PLOT_POINTS).astype(int)]
    points = [{
        "distance_m": round(float(x[i, 0]) * 1000, 1),
        "actual": float(y[i]),
        "ml_prediction": round(float(preds[best][i]), 2),
        "okumura_prediction": round(float(okumura[i]), 2),
        "log_distance_prediction": round(float(preds["log_distance"][i]), 2),
    } for i in order]

    max_dist = max(float(x.max()), 0.01)
    curve_d = np.array([[max_dist * (i + 1) / 30] for i in range(30)])
    log_curve = log_fit.predict(curve_d)
    curve = [{
        "distance_m": round(float(d) * 1000, 1),
        "okumura_prediction": round(tx_power_dbm - okumura_hata_path_loss(float(d), frequency_mhz), 2),
        "log_distance_prediction": round(float(lc), 2),
    } for d, lc in zip(curve_d.ravel(), log_curve, strict=True)]

    return {
        "reference": {"lat": reference_lat, "lon": reference_lon,
                      "frequency_mhz": frequency_mhz, "tx_power_dbm": tx_power_dbm},
        "data_points_used": len(rows),
        "cv_folds": k,
        "evaluation": {"random": random_cv, "spatial": spatial_cv},
        "log_distance_fit": log_fit.describe(),
        # Headline numbers (random k-fold), kept for simple clients:
        "model_rmse": random_cv["model_rmse"],
        "model_mae": random_cv["model_mae"],
        "best_model": best,
        "ml_rmse_db": random_cv["model_rmse"][best],
        "okumura_rmse_db": random_cv["model_rmse"]["okumura_hata"],
        "okumura_bias_db": round(float(np.mean(okumura - y)), 2),
        "fixed_bias_db": {name: round(float(np.mean(p - y)), 2) for name, p in fixed.items()},
        "improvement_pct": random_cv["improvement_vs_okumura_pct"],
        "points": points,
        "okumura_curve": curve,
    }


# --- how many measurements are enough? ----------------------------------------------

def learning_curve(rows, reference_lat, reference_lon,
                   frequency_mhz=config.DEFAULT_FREQ_MHZ,
                   tx_power_dbm=config.DEFAULT_TX_POWER_DBM,
                   repeats=3, seed=42):
    """Test error (RMSE, dB) against the number of training points.

    Each spatial cluster is held out in turn; models are trained on random
    subsets of the other clusters of growing size (repeated ``repeats``
    times) and tested on the held-out cluster.
    """
    if len(rows) < MIN_POINTS_FOR_CURVE:
        raise ValueError(
            f"Not enough data yet: {len(rows)} points found, need at least {MIN_POINTS_FOR_CURVE}."
        )
    x, y = build_features(rows, reference_lat, reference_lon)
    k = min(MAX_FOLDS, len(y) // 10)
    groups = spatial_groups(rows, k)
    splits = list(GroupKFold(n_splits=k).split(x, y, groups))
    smallest_train = min(len(train) for train, _ in splits)
    sizes = [s for s in CURVE_SIZES if s <= smallest_train]
    if not sizes or sizes[-1] < smallest_train:
        sizes.append(smallest_train)

    rng = np.random.default_rng(seed)
    names = (*ML_MODELS, "log_distance")
    sq_err = {name: {s: [] for s in sizes} for name in names}
    for train, test in splits:
        for s in sizes:
            for _ in range(repeats if s < len(train) else 1):
                subset = rng.choice(train, size=s, replace=False)
                for name, model in make_models().items():
                    pred = model.fit(x[subset], y[subset]).predict(x[test])
                    sq_err[name][s].extend(((y[test] - pred) ** 2).tolist())

    fixed = fixed_predictions(x, frequency_mhz, tx_power_dbm)
    return {
        "evaluation": "spatial",
        "folds": k,
        "repeats": repeats,
        "sizes": sizes,
        "rmse": {name: [round(float(np.sqrt(np.mean(sq_err[name][s]))), 2) for s in sizes]
                 for name in names},
        "okumura_rmse": _rmse(y, fixed["okumura_hata"]),
        "fixed_rmse": {name: _rmse(y, p) for name, p in fixed.items()},
        "data_points_used": len(rows),
    }


# --- measurement repeatability (noise floor) -------------------------------------------

def repeatability(measurements, reference_lat, reference_lon):
    """Spread of the signal while standing still at labelled stops.

    The pooled standard deviation is the measurement noise floor: no model
    can predict a single reading more accurately than this.
    """
    stops = {}
    for m in measurements:
        if m.get("stop_label") and m["signal_dbm"] is not None and m["latitude"] is not None:
            stops.setdefault(m["stop_label"], []).append(m)
    result, num, den = [], 0.0, 0
    for label, items in stops.items():
        sig = np.array([float(m["signal_dbm"]) for m in items])
        dist = np.mean([haversine_distance(reference_lat, reference_lon, m["latitude"], m["longitude"])
                        for m in items]) * 1000
        std = float(np.std(sig, ddof=1)) if len(sig) > 1 else 0.0
        if len(sig) > 1:
            num += (len(sig) - 1) * std ** 2
            den += len(sig) - 1
        result.append({
            "label": label, "points": len(sig), "distance_m": round(float(dist), 1),
            "mean_dbm": round(float(sig.mean()), 1), "std_db": round(std, 2),
            "min_dbm": int(sig.min()), "max_dbm": int(sig.max()),
        })
    return {
        "stops": result,
        "pooled_std_db": round(math.sqrt(num / den), 2) if den else None,
        "points": sum(s["points"] for s in result),
    }


# --- does a model trained on one session work on another? -----------------------------

def transfer(train_rows, train_ref, test_rows, test_ref,
             frequency_mhz=config.DEFAULT_FREQ_MHZ, tx_power_dbm=config.DEFAULT_TX_POWER_DBM):
    """Train on one session, test on another (each with its own reference point)."""
    for rows in (train_rows, test_rows):
        if len(rows) < MIN_POINTS_FOR_MODEL:
            raise ValueError(f"Each session needs at least {MIN_POINTS_FOR_MODEL} points.")
    x_tr, y_tr = build_features(train_rows, *train_ref)
    x_te, y_te = build_features(test_rows, *test_ref)
    rmse = {}
    for name, model in make_models().items():
        rmse[name] = _rmse(y_te, model.fit(x_tr, y_tr).predict(x_te))
    for name, pred in fixed_predictions(x_te, frequency_mhz, tx_power_dbm).items():
        rmse[name] = _rmse(y_te, pred)
    best = min(ML_MODELS, key=lambda n: rmse[n])
    return {
        "train_points": len(train_rows), "test_points": len(test_rows),
        "model_rmse": rmse, "best_model": best,
        "improvement_vs_log_distance_pct": _pct_better(rmse["log_distance"], rmse[best]),
    }


# --- predicted coverage map ----------------------------------------------------------

def predict_grid(rows, reference_lat, reference_lon, model_name="log_distance",
                 frequency_mhz=config.DEFAULT_FREQ_MHZ, tx_power_dbm=config.DEFAULT_TX_POWER_DBM,
                 max_cells_per_side=50):
    """Predicted signal on a grid around the measurements.

    With distance as the only feature the prediction depends on distance
    alone, so the map shows rings around the reference point.
    """
    if len(rows) < MIN_POINTS_FOR_MODEL:
        raise ValueError(f"Not enough data yet: need at least {MIN_POINTS_FOR_MODEL} points.")
    lats = [r[0] for r in rows] + [reference_lat]
    lons = [r[1] for r in rows] + [reference_lon]
    pad_lat = (max(lats) - min(lats)) * 0.2 + 1e-4
    pad_lon = (max(lons) - min(lons)) * 0.2 + 1e-4
    lat0, lat1 = min(lats) - pad_lat, max(lats) + pad_lat
    lon0, lon1 = min(lons) - pad_lon, max(lons) + pad_lon
    m_per_lon = 111_320 * math.cos(math.radians((lat0 + lat1) / 2))
    span_m = max((lat1 - lat0) * 111_320, (lon1 - lon0) * m_per_lon)
    cell_m = max(5.0, math.ceil(span_m / max_cells_per_side))
    dlat, dlon = cell_m / 111_320, cell_m / m_per_lon
    centres = [(la, lo) for la in np.arange(lat0 + dlat / 2, lat1, dlat)
               for lo in np.arange(lon0 + dlon / 2, lon1, dlon)]
    x_grid = np.array([[haversine_distance(reference_lat, reference_lon, la, lo)] for la, lo in centres])
    if model_name in FIXED_MODELS:
        pred = fixed_predictions(x_grid, frequency_mhz, tx_power_dbm)[model_name]
    else:
        models = make_models()
        if model_name not in models:
            raise KeyError(model_name)
        x, y = build_features(rows, reference_lat, reference_lon)
        pred = models[model_name].fit(x, y).predict(x_grid)
    return {
        "model": model_name,
        "cell_m": cell_m,
        "cell_deg": [round(dlat, 8), round(dlon, 8)],
        "cells": [[round(float(la), 7), round(float(lo), 7), round(float(v), 1)]
                  for (la, lo), v in zip(centres, pred, strict=True)],
    }


# --- command line --------------------------------------------------------------------

def main(argv=None):
    """Command-line report: python3 src/ml_model.py [session_id] [--curve]"""
    argv = sys.argv[1:] if argv is None else argv
    want_curve = "--curve" in argv
    ids = [a for a in argv if a != "--curve"]
    session_id = int(ids[0]) if ids else None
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

    rnd, spa = result["evaluation"]["random"], result["evaluation"]["spatial"]
    print(f"Points: {result['data_points_used']}  ({result['cv_folds']} folds)")
    print(f"{'model':20s} {'random CV':>10s} {'spatial CV':>11s}   (RMSE, dB)")
    for name in sorted(rnd["model_rmse"], key=lambda n: rnd["model_rmse"][n]):
        print(f"  {name:18s} {rnd['model_rmse'][name]:10.2f} {spa['model_rmse'][name]:11.2f}")
    fit = result["log_distance_fit"]
    print(f"Fitted log-distance: {fit['signal_at_1m_dbm']} dBm at 1 m, "
          f"path-loss exponent n = {fit['path_loss_exponent']}")
    for label, ev in (("random", rnd), ("spatial", spa)):
        print(f"[{label}] best ML = {ev['best_model']}: "
              f"{ev['improvement_vs_okumura_pct']:+.1f}% vs Okumura-Hata, "
              f"{ev['improvement_vs_log_distance_pct']:+.1f}% vs fitted log-distance")

    if want_curve:
        try:
            curve = learning_curve(rows, ref_lat, ref_lon)
        except ValueError as exc:
            print(exc)
            return 0
        print("Learning curve (spatial CV RMSE, dB):")
        print("  points " + " ".join(f"{s:>7d}" for s in curve["sizes"]))
        for name, values in curve["rmse"].items():
            print(f"  {name[:6]:6s} " + " ".join(f"{v:7.2f}" for v in values))
    return 0


if __name__ == "__main__":
    sys.exit(main())
