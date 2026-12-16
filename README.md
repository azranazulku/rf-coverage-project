# RF Coverage Survey

A low-cost Wi-Fi coverage mapping system built on a Raspberry Pi 4 and a u-blox NEO-6M GPS.
It records received signal strength (RSSI) together with GPS position while you walk,
shows the coverage live on a map, and compares **machine-learning predictions** of the
signal against the classical **Okumura-Hata path-loss model**.

The field workflow is controlled from a phone: the phone provides the Wi-Fi hotspot that is
measured, and the same phone runs the control app (an installable web app).

![CI](../../actions/workflows/ci.yml/badge.svg)

## Features

- **Phone control app** (`/control`, installable to the home screen): start/stop recording,
  live GPS fix / satellites / HDOP / SNR, live Wi-Fi signal and band, session track on a mini map,
  GPS-jamming hint when satellites are visible but no fix is possible.
- **Dashboard** (`/`): points / heatmap / route views, per-session statistics, chronological
  playback, CSV and GeoJSON export.
- **Sessions**: every field run is stored separately with its own reference point (signal source).
- **Model comparison**: Random Forest, Linear Regression, k-NN and Gradient Boosting vs.
  Okumura-Hata, evaluated with 5-fold cross-validation (RMSE, MAE, bias).
- **Runs by itself**: two systemd services start at boot; no terminal needed in the field.
- **Mock mode**: the whole system can be developed and demonstrated without hardware.

## Architecture

```mermaid
flowchart LR
    GPS[NEO-6M GPS] -->|UART| UNO[Arduino Uno]
    UNO -->|USB serial NMEA| COL
    subgraph Pi[Raspberry Pi 4]
        COL[collector.py<br/>GPS + Wi-Fi RSSI] --> DB[(SQLite)]
        WEB[server.py<br/>Flask + Waitress] --> DB
    end
    PHONE[Phone<br/>hotspot + control app] -->|HTTP| WEB
    PHONE -.->|Wi-Fi signal being measured| Pi
    MAC[Laptop<br/>dashboard] -->|HTTP| WEB
```

The collector runs continuously and publishes a status heartbeat; it only writes
measurements while a session is being recorded. The web app starts and stops sessions by
updating shared state in SQLite, so neither process needs root privileges.

## Hardware

| Part | Notes |
|------|-------|
| Raspberry Pi 4 Model B (4 GB) | Raspberry Pi OS Lite (64-bit) |
| Arduino Uno | Relays NMEA from the GPS to USB (`/dev/ttyUSB0`) |
| u-blox NEO-6M (GY-NEO6MV2) | VCC→5V, GND→GND, TX→D4, RX→D3 |
| Phone | Hotspot (signal source) and control app |
| Power bank | USB-C, for walking surveys |

## Quick start without hardware (macOS / Linux)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

export RF_CONTROL_TOKEN=dev-pin
python3 src/collector.py --mock &     # simulated GPS + Wi-Fi
python3 src/server.py                 # http://localhost:5000  and  /control
```

Open `/control`, enter `dev-pin`, start a session and watch points appear.
`python3 src/mock_data.py` creates a finished 150-point session in one go.

## Installation on the Raspberry Pi

```bash
git clone https://github.com/<your-user>/rf-coverage-project.git
cd rf-coverage-project
bash deploy/install.sh
```

The script installs the packages, creates `.env` with a random **control PIN**, and enables the
`rf-web` and `rf-collector` services. It prints the PIN and the URLs at the end.
To update later: `bash deploy/update.sh`.

On the phone open `http://<hostname>.local:5000/control` and use *Share → Add to Home Screen*.

See [docs/field-checklist.md](docs/field-checklist.md) for the complete field procedure.

## Configuration

All settings live in `.env` (see [.env.example](.env.example)): control PIN, port, serial port,
Wi-Fi interface and default model parameters.

## API

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/api/status` | – | Collector heartbeat, active session, latest point |
| GET | `/api/sessions` | – | All sessions with point counts |
| GET | `/api/measurements?session=<id\|all>` | – | Measurements |
| GET | `/api/stats?session=` | – | Min/max/mean/std, weak points, area |
| GET | `/api/compare?session=&lat=&lon=&freq=&tx=` | – | ML vs. Okumura-Hata |
| GET | `/api/export?format=csv\|geojson&session=` | – | Download |
| POST | `/api/sessions/start` | PIN | `{name, reference_here}` |
| POST | `/api/sessions/stop` | PIN | Stop the active session |
| POST | `/api/sessions/<id>/reference` | PIN | `{lat, lon}` or `{here: true}` |
| DELETE | `/api/sessions/<id>` | PIN | Delete a session and its points |

PIN-protected calls send the PIN in the `X-Control-Token` header.

## Methodology and limitations

- **Feature**: the only input feature is the great-circle distance to the reference point,
  so that the ML models and Okumura-Hata are compared on the same information.
- **Evaluation**: 5-fold cross-validation; every point is predicted by a model that did not see it.
- **Okumura-Hata** predicts path loss; received power is `Tx power − path loss` (Tx power is
  configurable, 20 dBm by default). The model was fitted for 150–1500 MHz and 1–20 km, so at
  2.4/5 GHz and distances of a few hundred metres it is an extrapolation. The reported *bias*
  shows how much of its error is a constant offset.
- RSSI from consumer Wi-Fi chips is quantised and averaged by the driver; one reading per second
  is stored.

Planned: LOS/NLOS and building-density features, more transmitters, COST-231 Hata and
log-distance baselines.

## Project structure

```
src/        collector.py, server.py, app.py, db.py, gps.py, wifi.py, ml_model.py, mock_data.py, config.py
templates/  index.html (dashboard), control.html (phone app)
static/     css, js, icons, manifest, vendored Leaflet
deploy/     systemd units, install.sh, update.sh
tests/      pytest suite
docs/       field checklist
```

## Security

See [SECURITY.md](SECURITY.md). Real field data contains precise locations and is never committed.

## License

MIT — see [LICENSE](LICENSE). Leaflet and Leaflet.heat are BSD-2-Clause licensed (`static/vendor/`).
