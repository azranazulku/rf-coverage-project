import json

import weather

SAMPLE = {
    "current": {
        "time": "2026-12-16T14:00", "temperature_2m": 6.4, "relative_humidity_2m": 81,
        "precipitation": 0.4, "rain": 0.4, "weather_code": 61, "cloud_cover": 100,
        "wind_speed_10m": 12.3, "is_day": 1,
    }
}


def test_parse():
    w = weather.parse(SAMPLE)
    assert w["temperature_c"] == 6.4 and w["description"] == "Light rain" and w["wet"] is True
    assert weather.parse({}) is None and weather.parse(None) is None


def test_url_rounds_coordinates():
    url = weather.build_url(39.925123, 32.837987)
    assert url.startswith("https://api.open-meteo.com/v1/forecast?")
    assert "latitude=39.93" in url and "longitude=32.84" in url
    assert "39.925123" not in url  # the exact position never leaves the device


def test_fetch_offline_returns_none(monkeypatch):
    def boom(*_args, **_kwargs):
        raise OSError("no network")
    monkeypatch.setattr(weather.urllib.request, "urlopen", boom)
    assert weather.fetch(39.9, 32.8) is None


def test_fetch_parses_response(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(SAMPLE).encode()

    monkeypatch.setattr(weather.urllib.request, "urlopen", lambda *a, **k: Resp())
    assert weather.fetch(39.9, 32.8)["humidity_pct"] == 81


def test_reader_caches_and_retries():
    calls, now = [], [0.0]

    def fetcher(lat, lon):
        calls.append((lat, lon))
        return None if len(calls) == 1 else {"temperature_c": 5}

    r = weather.WeatherReader(interval=600, retry=60, fetcher=fetcher, clock=lambda: now[0])
    assert r.get(1, 2) is None          # first attempt fails
    now[0] = 30
    assert r.get(1, 2) is None and len(calls) == 1   # waits for retry
    now[0] = 61
    assert r.get(1, 2) == {"temperature_c": 5}
    now[0] = 300
    r.get(1, 2)
    assert len(calls) == 2              # cached for the interval
