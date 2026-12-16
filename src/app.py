"""Web app and JSON API.

Read-only endpoints are open to anyone on the same network. Every action
that changes state (start/stop recording, move the reference point,
delete a session) needs the control token in the ``X-Control-Token``
header. Run it with ``python3 src/server.py`` (production server), not
with the Flask development server.
"""

import csv
import hmac
import io
import json
import statistics
import time
from functools import wraps

from flask import Flask, Response, abort, jsonify, render_template, request

import config
import db
import ml_model

MAX_SESSION_NAME = 80
MAX_NOTES = 500
MAX_STOP_LABEL = 40

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://*.tile.openstreetmap.org; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def create_app():
    app = Flask(
        __name__,
        template_folder=str(config.PROJECT_ROOT / "templates"),
        static_folder=str(config.PROJECT_ROOT / "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    app.json.sort_keys = False
    db.init_db()

    # --- helpers --------------------------------------------------------------

    def require_token(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            expected = config.control_token()
            if not expected:
                return jsonify(error="Control token is not configured on the device "
                                     "(set RF_CONTROL_TOKEN in .env)."), 503
            given = request.headers.get("X-Control-Token", "")
            if not hmac.compare_digest(given.encode(), expected.encode()):
                time.sleep(0.5)  # slows down guessing
                return jsonify(error="Wrong or missing control PIN."), 401
            return view(*args, **kwargs)
        return wrapper

    def session_arg():
        """?session=<id> for one session; missing or 'all' for every measurement."""
        raw = request.args.get("session", "all")
        if raw in ("", "all"):
            return None
        try:
            return int(raw)
        except ValueError:
            abort(400, description="session must be an integer id or 'all'")

    def float_arg(name, default, low, high):
        raw = request.args.get(name)
        if raw in (None, ""):
            return default
        try:
            value = float(raw)
        except ValueError:
            abort(400, description=f"{name} must be a number")
        if not low <= value <= high:
            abort(400, description=f"{name} must be between {low} and {high}")
        return value

    def json_body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def latest_weather():
        status, _ = db.get_state("collector_status", {})
        return (status or {}).get("weather")

    def current_position():
        status, _ = db.get_state("collector_status", {})
        gps = (status or {}).get("gps") or {}
        if not gps.get("fix"):
            return None
        return gps["lat"], gps["lon"]

    # --- security headers & errors -------------------------------------------

    @app.after_request
    def security_headers(resp):
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        else:
            # Pages and static files: the browser must re-check them, so an update on
            # the Pi is picked up on the next load instead of mixing old and new code.
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(413)
    def json_error(err):
        if request.path.startswith("/api/"):
            return jsonify(error=getattr(err, "description", str(err))), err.code
        return err

    # --- pages ----------------------------------------------------------------

    @app.route("/")
    def dashboard():
        return render_template("index.html")

    @app.route("/control")
    def control():
        return render_template("control.html")

    @app.route("/manifest.webmanifest")
    def manifest():
        return app.send_static_file("manifest.webmanifest"), 200, {
            "Content-Type": "application/manifest+json"}

    # --- read-only API --------------------------------------------------------

    @app.route("/api/status")
    def status():
        collector, updated = db.get_state("collector_status", None)
        age = time.time() - updated if updated else None
        active_id = db.active_session_id()
        return jsonify(
            collector=collector,
            collector_online=age is not None and age <= config.COLLECTOR_STALE_SECONDS,
            collector_age_s=round(age, 1) if age is not None else None,
            active_session=db.get_session(active_id) if active_id is not None else None,
            latest=db.latest_measurement(active_id) if active_id is not None else db.latest_measurement(),
            control_configured=bool(config.control_token()),
        )

    @app.route("/api/sessions")
    def sessions():
        return jsonify(db.list_sessions())

    @app.route("/api/sessions/<int:session_id>")
    def session_detail(session_id):
        session = db.get_session(session_id)
        if session is None:
            abort(404, description="session not found")
        return jsonify(session)

    @app.route("/api/measurements")
    def measurements():
        return jsonify(db.fetch_measurements(session_arg()))

    @app.route("/api/stats")
    def stats():
        rows = db.fetch_measurements(session_arg())
        signals = [r["signal_dbm"] for r in rows if r["signal_dbm"] is not None]
        located = [r for r in rows if r["latitude"] is not None and r["longitude"] is not None]
        result = {
            "point_count": len(rows),
            "signal_count": len(signals),
            "min_dbm": None, "max_dbm": None, "avg_dbm": None, "stdev_dbm": None,
            "weak_point_count": 0,
            "weak_threshold_dbm": config.WEAK_SIGNAL_THRESHOLD_DBM,
            "coverage_area_km2": None,
            "bbox": None,
        }
        if signals:
            result.update(
                min_dbm=min(signals),
                max_dbm=max(signals),
                avg_dbm=round(sum(signals) / len(signals), 1),
                stdev_dbm=round(statistics.pstdev(signals), 1) if len(signals) > 1 else 0.0,
                weak_point_count=sum(1 for s in signals if s <= config.WEAK_SIGNAL_THRESHOLD_DBM),
            )
        if len(located) >= 2:
            lats = [r["latitude"] for r in located]
            lons = [r["longitude"] for r in located]
            bbox = {"min_lat": min(lats), "max_lat": max(lats),
                    "min_lon": min(lons), "max_lon": max(lons)}
            width = ml_model.haversine_distance(bbox["min_lat"], bbox["min_lon"],
                                                bbox["min_lat"], bbox["max_lon"])
            height = ml_model.haversine_distance(bbox["min_lat"], bbox["min_lon"],
                                                 bbox["max_lat"], bbox["min_lon"])
            result.update(bbox=bbox, coverage_area_km2=round(width * height, 4))
        return jsonify(result)

    def session_reference(session_id):
        if session_id is not None:
            session = db.get_session(session_id)
            if session and session["ref_lat"] is not None:
                return session["ref_lat"], session["ref_lon"]
        return config.DEFAULT_REF_LAT, config.DEFAULT_REF_LON

    def model_inputs(session_id):
        """Quality-filtered rows and model parameters for one session (or all)."""
        measurements, excluded = ml_model.quality_filter(db.fetch_measurements(session_id))
        ref_lat, ref_lon = session_reference(session_id)
        freqs = [r["freq_mhz"] for r in measurements if r.get("freq_mhz")]
        default_freq = statistics.median(freqs) if freqs else config.DEFAULT_FREQ_MHZ
        return {
            "rows": ml_model.usable_rows(measurements),
            "excluded": excluded,
            "lat": float_arg("lat", ref_lat, -90, 90),
            "lon": float_arg("lon", ref_lon, -180, 180),
            "freq": float_arg("freq", default_freq, 100, 7000),
            "tx": float_arg("tx", config.DEFAULT_TX_POWER_DBM, -30, 40),
        }

    def not_enough(found, needed):
        # Fixed message built here; exception text is never sent to the client.
        return jsonify(error=f"Not enough data yet: {found} points found, need at least {needed}."), 400

    @app.route("/api/compare")
    def compare():
        m = model_inputs(session_arg())
        if len(m["rows"]) < ml_model.MIN_POINTS_FOR_MODEL:
            return not_enough(len(m["rows"]), ml_model.MIN_POINTS_FOR_MODEL)
        result = ml_model.compare_models(m["rows"], m["lat"], m["lon"], m["freq"], m["tx"])
        result["excluded_low_quality"] = m["excluded"]
        return jsonify(result)

    @app.route("/api/learning-curve")
    def learning_curve():
        m = model_inputs(session_arg())
        if len(m["rows"]) < ml_model.MIN_POINTS_FOR_CURVE:
            return not_enough(len(m["rows"]), ml_model.MIN_POINTS_FOR_CURVE)
        result = ml_model.learning_curve(m["rows"], m["lat"], m["lon"], m["freq"], m["tx"])
        result["excluded_low_quality"] = m["excluded"]
        return jsonify(result)

    @app.route("/api/repeatability")
    def repeatability():
        session_id = session_arg()
        ref = session_reference(session_id)
        return jsonify(ml_model.repeatability(db.fetch_measurements(session_id), *ref))

    @app.route("/api/transfer")
    def transfer():
        ids = []
        for key in ("train", "test"):
            try:
                ids.append(int(request.args.get(key, "")))
            except ValueError:
                abort(400, description=f"{key} must be a session id")
        if ids[0] == ids[1]:
            abort(400, description="choose two different sessions")
        train, test = (model_inputs(sid) for sid in ids)
        for side in (train, test):
            if len(side["rows"]) < ml_model.MIN_POINTS_FOR_MODEL:
                return not_enough(len(side["rows"]), ml_model.MIN_POINTS_FOR_MODEL)
        result = ml_model.transfer(train["rows"], session_reference(ids[0]),
                                   test["rows"], session_reference(ids[1]),
                                   test["freq"], test["tx"])
        result.update(train_session=ids[0], test_session=ids[1])
        return jsonify(result)

    @app.route("/api/predict-grid")
    def predict_grid():
        m = model_inputs(session_arg())
        model = request.args.get("model", "log_distance")
        if model not in (*ml_model.ML_MODELS, "log_distance", *ml_model.FIXED_MODELS):
            abort(400, description="unknown model")
        if len(m["rows"]) < ml_model.MIN_POINTS_FOR_MODEL:
            return not_enough(len(m["rows"]), ml_model.MIN_POINTS_FOR_MODEL)
        return jsonify(ml_model.predict_grid(m["rows"], m["lat"], m["lon"], model, m["freq"], m["tx"]))

    @app.route("/api/export")
    def export():
        session_id = session_arg()
        fmt = request.args.get("format", "csv")
        rows = db.fetch_measurements(session_id)
        suffix = f"session{session_id}" if session_id is not None else "all"
        fields = ["id", "session_id", "timestamp", "latitude", "longitude", "signal_dbm",
                  "satellites", "hdop", "ssid", "freq_mhz"]

        if fmt == "geojson":
            features = [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [r["longitude"], r["latitude"]]},
                "properties": {k: r.get(k) for k in fields if k not in ("latitude", "longitude")},
            } for r in rows if r["latitude"] is not None and r["longitude"] is not None]
            return Response(
                json.dumps({"type": "FeatureCollection", "features": features}, indent=2),
                mimetype="application/geo+json",
                headers={"Content-Disposition": f"attachment; filename=rf_{suffix}.geojson"},
            )
        if fmt != "csv":
            abort(400, description="format must be csv or geojson")

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(fields)
        for r in rows:
            writer.writerow([_csv_safe(r.get(k)) for k in fields])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=rf_{suffix}.csv"})

    # --- control API (token required) ----------------------------------------

    @app.route("/api/auth/check", methods=["POST"])
    @require_token
    def auth_check():
        return jsonify(ok=True)

    @app.route("/api/sessions/start", methods=["POST"])
    @require_token
    def start_session():
        body = json_body()
        name = str(body.get("name") or "").strip()[:MAX_SESSION_NAME]
        if not name:
            name = "Session " + db.now_iso()[:16].replace("T", " ")
        ref = current_position() if body.get("reference_here") else None
        session_id = db.start_session(name, *(ref or (None, None)))
        notes = str(body.get("notes") or "").strip()[:MAX_NOTES]
        if notes:
            db.set_session_notes(session_id, notes)
        db.set_session_weather(session_id, "start", latest_weather())
        result = db.get_session(session_id)
        if body.get("reference_here") and ref is None:
            result["warning"] = ("Recording started, but the GPS has no fix yet, so the reference "
                                 "point was not set. Tap 'Set reference point' once the GPS fixes.")
        return jsonify(result), 201

    @app.route("/api/sessions/stop", methods=["POST"])
    @require_token
    def stop_session():
        session_id = db.stop_session()
        if session_id is None:
            return jsonify(error="No session is being recorded."), 409
        db.set_session_weather(session_id, "end", latest_weather())
        return jsonify(db.get_session(session_id))

    @app.route("/api/sessions/<int:session_id>/reference", methods=["POST"])
    @require_token
    def set_reference(session_id):
        body = json_body()
        if body.get("here"):
            pos = current_position()
            if pos is None:
                return jsonify(error="GPS has no fix yet, cannot use the current position."), 409
            lat, lon = pos
        else:
            try:
                lat, lon = float(body["lat"]), float(body["lon"])
            except (KeyError, TypeError, ValueError):
                abort(400, description="send {here: true} or numeric lat and lon")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                abort(400, description="lat/lon out of range")
        if not db.update_session_reference(session_id, lat, lon):
            abort(404, description="session not found")
        return jsonify(db.get_session(session_id))

    @app.route("/api/sessions/<int:session_id>/notes", methods=["POST"])
    @require_token
    def set_notes(session_id):
        notes = str(json_body().get("notes") or "").strip()[:MAX_NOTES]
        if not db.set_session_notes(session_id, notes or None):
            abort(404, description="session not found")
        return jsonify(db.get_session(session_id))

    @app.route("/api/stops/start", methods=["POST"])
    @require_token
    def start_stop():
        if db.active_session_id() is None:
            return jsonify(error="Start a recording session first."), 409
        label = str(json_body().get("label") or "").strip()[:MAX_STOP_LABEL]
        if not label:
            label = "stop " + db.now_iso()[11:19]
        db.start_stop(label)
        return jsonify(active_stop=label)

    @app.route("/api/stops/end", methods=["POST"])
    @require_token
    def end_stop():
        label = db.end_stop()
        if label is None:
            return jsonify(error="No stop is active."), 409
        return jsonify(ended=label)

    @app.route("/api/sessions/<int:session_id>", methods=["DELETE"])
    @require_token
    def delete_session(session_id):
        if not db.delete_session(session_id):
            abort(404, description="session not found")
        return jsonify(ok=True)

    return app


def _csv_safe(value):
    """Stop spreadsheet formula injection through text fields such as the SSID."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


if __name__ == "__main__":
    print("Use `python3 src/server.py` to run the app (production server).")
