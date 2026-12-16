import db

PIN = {"X-Control-Token": "test-pin"}


def test_pages_and_security_headers(client):
    for path in ("/", "/control", "/manifest.webmanifest"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "default-src 'self'" in resp.headers["Content-Security-Policy"]
        assert resp.headers["X-Frame-Options"] == "DENY"
        assert resp.headers["Cache-Control"] == "no-cache"
    assert client.get("/static/js/dashboard.js").headers["Cache-Control"] == "no-cache"
    assert client.get("/api/status").headers["Cache-Control"] == "no-store"


def test_control_requires_pin(client):
    assert client.post("/api/sessions/start", json={}).status_code == 401
    assert client.post("/api/sessions/start", json={}, headers={"X-Control-Token": "nope"}).status_code == 401
    assert client.post("/api/sessions/stop").status_code == 401


def test_control_disabled_without_configured_pin(client, monkeypatch):
    monkeypatch.setenv("RF_CONTROL_TOKEN", "")
    assert client.post("/api/sessions/start", json={}, headers=PIN).status_code == 503


def test_session_lifecycle(client):
    resp = client.post("/api/sessions/start", json={"name": "walk <script>"}, headers=PIN)
    assert resp.status_code == 201
    sid = resp.get_json()["id"]
    assert client.get("/api/status").get_json()["active_session"]["id"] == sid

    for i in range(12):
        db.insert_measurement(sid, 39.925 + i * 1e-4, 32.837, -40 - i * 3, freq_mhz=2437)

    stats = client.get(f"/api/stats?session={sid}").get_json()
    assert stats["point_count"] == 12 and stats["max_dbm"] == -40

    cmp = client.get(f"/api/compare?session={sid}").get_json()
    assert cmp["reference"]["frequency_mhz"] == 2437

    csv = client.get(f"/api/export?format=csv&session={sid}")
    assert csv.status_code == 200 and csv.data.decode().count("\n") == 13

    assert client.post("/api/sessions/stop", headers=PIN).status_code == 200
    assert client.get("/api/status").get_json()["active_session"] is None
    assert client.post("/api/sessions/stop", headers=PIN).status_code == 409

    ref = client.post(f"/api/sessions/{sid}/reference", json={"lat": 39.9, "lon": 32.8}, headers=PIN)
    assert ref.get_json()["ref_lat"] == 39.9

    assert client.delete(f"/api/sessions/{sid}", headers=PIN).status_code == 200
    assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_reference_here_without_fix(client):
    resp = client.post("/api/sessions/start", json={"reference_here": True}, headers=PIN)
    assert "warning" in resp.get_json()


def test_input_validation(client):
    assert client.get("/api/measurements?session=abc").status_code == 400
    assert client.get("/api/compare?lat=999").status_code == 400
    assert client.get("/api/export?format=exe").status_code == 400
    bad = client.post("/api/sessions/1/reference", json={"lat": "x"}, headers=PIN)
    assert bad.status_code == 400


def test_csv_formula_injection_is_neutralised(client):
    sid = db.create_session("s")
    db.insert_measurement(sid, 39.9, 32.8, -50, ssid="=HYPERLINK(\"x\")")
    body = client.get(f"/api/export?format=csv&session={sid}").data.decode()
    assert "'=HYPERLINK" in body


def test_legacy_database_is_upgraded(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE measurements (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT, "
                 "latitude REAL, longitude REAL, signal_dbm INTEGER)")
    conn.execute("INSERT INTO measurements (timestamp, latitude, longitude, signal_dbm) "
                 "VALUES ('t', 39.9, 32.8, -60)")
    conn.commit()
    conn.close()
    monkeypatch.setenv("RF_DB_PATH", str(path))
    db.init_db()
    rows = db.fetch_measurements()
    assert len(rows) == 1 and "session_id" in rows[0]


def test_compare_not_enough_data_message(client):
    resp = client.get("/api/compare")
    assert resp.status_code == 400
    assert resp.get_json()["error"].startswith("Not enough data yet: 0 points")


def test_learning_curve_endpoint(client):
    assert client.get("/api/learning-curve").status_code == 400
    sid = db.create_session("curve")
    for i in range(40):
        db.insert_measurement(sid, 39.925 + (i % 8) * 1e-4, 32.837 + (i // 8) * 1e-4, -40 - i)
    resp = client.get(f"/api/learning-curve?session={sid}")
    assert resp.status_code == 200
    assert resp.get_json()["evaluation"] == "spatial"


def test_stops_and_repeatability(client):
    assert client.post("/api/stops/start", json={"label": "10 m"}, headers=PIN).status_code == 409
    sid = client.post("/api/sessions/start", json={"name": "rep", "notes": "sunny, park"},
                      headers=PIN).get_json()["id"]
    assert db.get_session(sid)["notes"] == "sunny, park"
    started = client.post("/api/stops/start", json={"label": "10 m"}, headers=PIN)
    assert started.get_json()["active_stop"] == "10 m"
    for sig in (-50, -52, -51):
        db.insert_measurement(sid, 39.9251, 32.837, sig, stop_label=db.active_stop())
    assert client.post("/api/stops/end", headers=PIN).status_code == 200
    assert client.post("/api/stops/end", headers=PIN).status_code == 409
    rep = client.get(f"/api/repeatability?session={sid}").get_json()
    assert rep["stops"][0]["label"] == "10 m" and rep["stops"][0]["points"] == 3
    notes = client.post(f"/api/sessions/{sid}/notes", json={"notes": "windy"}, headers=PIN)
    assert notes.get_json()["notes"] == "windy"


def test_transfer_and_grid_endpoints(client):
    ids = []
    for name in ("a", "b"):
        sid = db.create_session(name, 39.925, 32.837)
        for i in range(15):
            db.insert_measurement(sid, 39.925 + i * 1e-4, 32.837, -40 - 2 * i, hdop=1.0, satellites=8)
        ids.append(sid)
    t = client.get(f"/api/transfer?train={ids[0]}&test={ids[1]}")
    assert t.status_code == 200 and t.get_json()["test_session"] == ids[1]
    assert client.get(f"/api/transfer?train={ids[0]}&test={ids[0]}").status_code == 400
    g = client.get(f"/api/predict-grid?session={ids[0]}&model=random_forest")
    assert g.status_code == 200 and g.get_json()["cells"]
    assert client.get(f"/api/predict-grid?session={ids[0]}&model=evil").status_code == 400


def test_low_quality_points_are_excluded(client):
    sid = db.create_session("q")
    for i in range(12):
        db.insert_measurement(sid, 39.925 + i * 1e-4, 32.837, -40 - i, hdop=1.0, satellites=8)
    db.insert_measurement(sid, 39.93, 32.84, -99, hdop=9.9, satellites=3)
    assert client.get(f"/api/compare?session={sid}").get_json()["excluded_low_quality"] == 1


def test_weather_snapshots_on_start_and_stop(client):
    db.set_state("collector_status", {"weather": {"temperature_c": 7.0, "description": "Overcast"}})
    sid = client.post("/api/sessions/start", json={"name": "w"}, headers=PIN).get_json()["id"]
    db.set_state("collector_status", {"weather": {"temperature_c": 5.0, "description": "Light rain"}})
    client.post("/api/sessions/stop", headers=PIN)
    w = client.get(f"/api/sessions/{sid}").get_json()["weather"]
    assert w["start"]["temperature_c"] == 7.0 and w["end"]["description"] == "Light rain"
