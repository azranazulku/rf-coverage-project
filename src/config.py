"""Runtime configuration.

Every setting can be overridden with an environment variable. On the
Raspberry Pi the systemd units load them from the project's ``.env`` file
(see ``.env.example``). Nothing secret is ever hard-coded here.
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return int(default)


def db_path():
    return Path(os.environ.get("RF_DB_PATH", PROJECT_ROOT / "data" / "rf_data.db"))


def control_token():
    """Shared secret required for every state-changing API call.

    Empty means "not configured": the API then refuses all write actions.
    """
    return os.environ.get("RF_CONTROL_TOKEN", "").strip()


# Listen on all interfaces: the phone must reach the Pi over the LAN/hotspot.
HOST = os.environ.get("RF_HOST", "0.0.0.0")  # nosec B104
PORT = _env_int("RF_PORT", 5000)

GPS_PORT = os.environ.get("RF_GPS_PORT", "/dev/ttyUSB0")
GPS_BAUD = _env_int("RF_GPS_BAUD", 9600)
WIFI_IFACE = os.environ.get("RF_WIFI_IFACE", "wlan0")

# Default reference point (signal source) used when a session has none.
DEFAULT_REF_LAT = _env_float("RF_DEFAULT_REF_LAT", 39.925)
DEFAULT_REF_LON = _env_float("RF_DEFAULT_REF_LON", 32.837)
DEFAULT_FREQ_MHZ = _env_float("RF_DEFAULT_FREQ_MHZ", 2437)
DEFAULT_TX_POWER_DBM = _env_float("RF_DEFAULT_TX_POWER_DBM", 20)

# Quality filter for the model analysis: points with a weak GPS position are left out.
MAX_HDOP = _env_float("RF_MAX_HDOP", 2.5)
MIN_SATELLITES = _env_int("RF_MIN_SATELLITES", 4)

# Automatic weather from Open-Meteo (needs internet through the hotspot). "off" disables it.
WEATHER_ENABLED = os.environ.get("RF_WEATHER", "on").strip().lower() != "off"

WEAK_SIGNAL_THRESHOLD_DBM = -80

# A collector heartbeat older than this is shown as "offline".
COLLECTOR_STALE_SECONDS = 10
