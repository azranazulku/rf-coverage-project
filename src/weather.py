"""Current weather at the survey site from Open-Meteo (free, no API key).

The Pi reaches the internet through the phone's hotspot. Coordinates are
rounded to 2 decimals (about 1 km) before they leave the device, which is
plenty for weather and keeps the exact survey position private.

Why record it: at 2.4/5 GHz and a few hundred metres, rain itself attenuates
the signal very little (rain scattering matters above about 10 GHz), but wet
foliage, wet surfaces and crowds can add a few dB. Recording the conditions
lets those effects be checked instead of guessed.
"""

import json
import time
import urllib.parse
import urllib.request

API_URL = "https://api.open-meteo.com/v1/forecast"
FIELDS = ("temperature_2m", "relative_humidity_2m", "precipitation", "rain",
          "weather_code", "cloud_cover", "wind_speed_10m", "is_day")

# WMO weather interpretation codes, as used by Open-Meteo.
WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Heavy freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Heavy freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Light showers", 81: "Showers", 82: "Violent showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with heavy hail",
}
WET_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}


def build_url(lat, lon):
    query = urllib.parse.urlencode({
        "latitude": f"{round(lat, 2):.2f}",
        "longitude": f"{round(lon, 2):.2f}",
        "current": ",".join(FIELDS),
        "wind_speed_unit": "kmh",
        "timezone": "auto",
    })
    return f"{API_URL}?{query}"


def parse(payload):
    """Open-Meteo JSON -> compact dict, or None if it is not usable."""
    current = (payload or {}).get("current")
    if not isinstance(current, dict) or current.get("temperature_2m") is None:
        return None
    code = current.get("weather_code")
    return {
        "time": current.get("time"),
        "temperature_c": current.get("temperature_2m"),
        "humidity_pct": current.get("relative_humidity_2m"),
        "precipitation_mm": current.get("precipitation"),
        "rain_mm": current.get("rain"),
        "cloud_cover_pct": current.get("cloud_cover"),
        "wind_kmh": current.get("wind_speed_10m"),
        "is_day": bool(current.get("is_day", 1)),
        "code": code,
        "description": WMO_CODES.get(code, "Unknown"),
        "wet": code in WET_CODES or (current.get("precipitation") or 0) > 0,
    }


def fetch(lat, lon, timeout=5):
    """Current weather near (lat, lon), or None when offline or on error."""
    url = build_url(lat, lon)
    if not url.startswith("https://api.open-meteo.com/"):
        return None
    try:
        # The URL is built here from a fixed https host and checked above.
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 # nosec B310
            return parse(json.loads(resp.read().decode("utf-8")))
    except (OSError, ValueError):
        return None


class WeatherReader:
    """Fetches at most every ``interval`` seconds; retries sooner after a failure."""

    def __init__(self, interval=600, retry=60, fetcher=fetch, clock=time.monotonic):
        self.interval, self.retry = interval, retry
        self.fetcher, self.clock = fetcher, clock
        self.last, self.next_at = None, 0.0

    def get(self, lat, lon):
        now = self.clock()
        if now >= self.next_at and lat is not None and lon is not None:
            result = self.fetcher(lat, lon)
            if result is not None:
                self.last = result
                self.next_at = now + self.interval
            else:
                self.next_at = now + self.retry
        return self.last
