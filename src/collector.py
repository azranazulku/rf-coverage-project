"""Field data collector.

Runs all the time (as a systemd service on the Raspberry Pi):
  * reads NMEA sentences from the GPS (Arduino on /dev/ttyUSB0),
  * reads the Wi-Fi signal strength of wlan0 once per GPS fix epoch,
  * publishes a live status heartbeat that the phone app shows,
  * writes a measurement only while a session is being recorded
    (started/stopped from the web app).

Usage:
    python3 src/collector.py           # real hardware
    python3 src/collector.py --mock    # simulated GPS + signal (no hardware needed)
"""

import argparse
import math
import random
import signal
import sys
import time

import config
import db
import power
import weather
import wifi
from gps import GpsState

HEARTBEAT_INTERVAL_S = 1.0
POWER_INTERVAL_S = 10.0

_running = True


def _stop(_signum, _frame):
    global _running
    _running = False


def publish_status(mode, gps_connected, gps_state, link, session_id, health=None, wx=None):
    db.set_state("collector_status", {
        "mode": mode,
        "gps_connected": gps_connected,
        "gps": gps_state.as_dict(),
        "wifi": link,
        "recording_session_id": session_id,
        "active_stop": db.active_stop() if session_id is not None else None,
        "power": health,
        "weather": wx,
        "time": db.now_iso(),
    })


class HealthReader:
    """Reads power/temperature at most every POWER_INTERVAL_S seconds."""

    def __init__(self, reader=power.read_health):
        self.reader = reader
        self.last = None
        self.at = -1e9

    def get(self):
        now = time.monotonic()
        if now - self.at >= POWER_INTERVAL_S:
            self.last, self.at = self.reader(), now
        return self.last


def weather_position(gps_state, session_id):
    """Where to ask for weather: GPS fix, else the session's reference, else the default."""
    if gps_state.fix:
        return gps_state.lat, gps_state.lon
    if session_id is not None:
        session = db.get_session(session_id)
        if session and session["ref_lat"] is not None:
            return session["ref_lat"], session["ref_lon"]
    return config.DEFAULT_REF_LAT, config.DEFAULT_REF_LON


def make_weather_reader():
    return weather.WeatherReader() if config.WEATHER_ENABLED else None


def read_weather(reader, gps_state, session_id):
    return reader.get(*weather_position(gps_state, session_id)) if reader else None


def record_if_active(session_id, gps_state, link):
    if session_id is None or not gps_state.fix:
        return False
    db.insert_measurement(
        session_id,
        gps_state.lat,
        gps_state.lon,
        link["signal_dbm"] if link else None,
        satellites=gps_state.satellites,
        hdop=gps_state.hdop,
        ssid=link["ssid"] if link else None,
        freq_mhz=link["freq_mhz"] if link else None,
        stop_label=db.active_stop(),
    )
    return True


# --- real hardware -----------------------------------------------------------

def run_hardware():
    import serial  # imported here so --mock works on machines without pyserial

    gps_state = GpsState()
    health = HealthReader()
    wx = make_weather_reader()
    ser = None
    last_beat = 0.0
    print(f"Collector started (GPS {config.GPS_PORT}, Wi-Fi {config.WIFI_IFACE}). Ctrl+C to stop.")
    while _running:
        if ser is None:
            try:
                ser = serial.Serial(config.GPS_PORT, config.GPS_BAUD, timeout=1)
                print(f"GPS connected on {config.GPS_PORT}")
            except (serial.SerialException, OSError) as exc:
                gps_state = GpsState()
                session_id = db.active_session_id()
                publish_status("hardware", False, gps_state, wifi.read_link(config.WIFI_IFACE),
                               session_id, health.get(), read_weather(wx, gps_state, session_id))
                print(f"GPS not available ({exc}); retrying in 3 s")
                time.sleep(3)
                continue

        try:
            line = ser.readline().decode("ascii", errors="replace")
        except (serial.SerialException, OSError) as exc:
            print(f"GPS read error ({exc}); reconnecting")
            ser.close()
            ser = None
            continue

        new_epoch = gps_state.update(line) if line else False
        now = time.monotonic()
        if new_epoch or now - last_beat >= HEARTBEAT_INTERVAL_S * 3:
            link = wifi.read_link(config.WIFI_IFACE)
            session_id = db.active_session_id()
            if new_epoch and record_if_active(session_id, gps_state, link):
                sig = link["signal_dbm"] if link else None
                print(f"session {session_id} | {gps_state.lat:.6f}, {gps_state.lon:.6f} | {sig} dBm")
            publish_status("hardware", True, gps_state, link, session_id, health.get(),
                           read_weather(wx, gps_state, session_id))
            last_beat = now

    if ser is not None:
        ser.close()


# --- simulation --------------------------------------------------------------

def simulate_signal_dbm(distance_m, rng, tx_power_dbm=-35):
    """Log-distance path loss + Gaussian noise + occasional deep fade."""
    distance_m = max(distance_m, 1.0)
    dbm = tx_power_dbm - 22 * math.log10(distance_m) + rng.gauss(0, 3.5)
    if rng.random() < 0.05:
        dbm -= rng.uniform(10, 25)
    return int(max(-100, min(-25, round(dbm))))


def offset_latlon(lat, lon, north_m, east_m):
    return (lat + north_m / 111_320,
            lon + east_m / (111_320 * math.cos(math.radians(lat))))


def run_mock(interval_s=1.0, max_radius_m=180.0):
    # Simulation only, not security related.
    rng = random.Random()  # nosec B311
    gps_state = GpsState()
    wx = make_weather_reader()
    x = y = 0.0
    heading = rng.uniform(0, 2 * math.pi)
    print("Mock collector started (no hardware). Ctrl+C to stop.")
    while _running:
        heading += rng.uniform(-0.6, 0.6)
        step = 0.0 if db.active_stop() else rng.uniform(2, 6)
        nx, ny = x + step * math.cos(heading), y + step * math.sin(heading)
        if math.hypot(nx, ny) > max_radius_m:
            heading += math.pi
            nx, ny = x + step * math.cos(heading), y + step * math.sin(heading)
        x, y = nx, ny

        session_id = db.active_session_id()
        ref_lat, ref_lon = config.DEFAULT_REF_LAT, config.DEFAULT_REF_LON
        if session_id is not None:
            session = db.get_session(session_id)
            if session and session["ref_lat"] is not None:
                ref_lat, ref_lon = session["ref_lat"], session["ref_lon"]

        lat, lon = offset_latlon(ref_lat, ref_lon, y, x)
        gps_state.fix, gps_state.lat, gps_state.lon = True, lat, lon
        gps_state.satellites, gps_state.hdop = rng.randint(6, 10), round(rng.uniform(0.8, 1.6), 1)
        gps_state.in_view, gps_state.max_snr = 11, rng.randint(38, 45)
        link = {"signal_dbm": simulate_signal_dbm(math.hypot(x, y), rng),
                "ssid": "mock-hotspot", "freq_mhz": 2437}

        if record_if_active(session_id, gps_state, link):
            print(f"session {session_id} | {lat:.6f}, {lon:.6f} | {link['signal_dbm']} dBm (mock)")
        mock_health = {"temp_c": round(rng.uniform(48, 56), 1),
                       "flags": power.parse_throttled("throttled=0x0")}
        publish_status("mock", True, gps_state, link, session_id, mock_health,
                       read_weather(wx, gps_state, session_id))
        time.sleep(interval_s)


def main(argv=None):
    parser = argparse.ArgumentParser(description="RF coverage field collector")
    parser.add_argument("--mock", action="store_true", help="simulate GPS and Wi-Fi (no hardware)")
    parser.add_argument("--interval", type=float, default=1.0, help="--mock: seconds between points")
    args = parser.parse_args(argv)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    db.init_db()
    if args.mock:
        run_mock(args.interval)
    else:
        run_hardware()
    print("Collector stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
