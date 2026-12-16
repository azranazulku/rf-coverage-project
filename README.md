# RF Coverage Survey

A low-cost Wi-Fi coverage mapping system built on a Raspberry Pi 4 and a u-blox NEO-6M GPS.
It records received signal strength (RSSI) together with GPS position while you walk and
shows the coverage live on a map. The research question: **is machine learning's advantage
over classical propagation models real when it is tested fairly?** Four ML regressors are
compared with a fitted log-distance model and three fixed formulas (Okumura-Hata, COST-231 Hata,
free-space) under random and spatial cross-validation, against a measured noise floor.

The field workflow is controlled from a phone: the phone provides the Wi-Fi hotspot that is
measured, and the same phone runs the control app (an installable web app).

[![CI](https://github.com/azranazulku/rf-coverage-project/actions/workflows/ci.yml/badge.svg)](https://github.com/azranazulku/rf-coverage-project/actions/workflows/ci.yml)

## Features

- **Phone control app** (`/control`, installable to the home screen): start/stop recording,
  live GPS fix / satellites / HDOP / SNR, live Wi-Fi signal and band, session track on a mini map,
  GPS-jamming hint when satellites are visible but no fix is possible.
- **Dashboard** (`/`): points / heatmap / route views, per-session statistics, chronological
  playback, CSV and GeoJSON export.
- **Sessions**: every field run is stored separately with its own reference point (signal source).
- **Model comparison**: four ML regressors vs. a fitted log-distance model and three fixed formulas
  (Okumura-Hata, COST-231 Hata, free-space), under random and spatial cross-validation, plus a
  learning curve (how many points are enough) and a cross-session test (train on one walk, test on another).
- **Measurement repeatability**: "Hold here" static stops on the phone; the pooled spread is the noise floor
  that no model can beat.
- **Predicted coverage map** from any model, drawn on the dashboard map.
- **Quality filter**: points with HDOP above 2.5 or fewer than 4 satellites are left out of the analysis.
- **Pi health**: under-voltage / throttling and CPU temperature shown on the phone (power banks often sag).
- **Automatic weather** from Open-Meteo (temperature, humidity, precipitation, wind, cloud cover), shown live on
  the phone and saved with each session at start and end. At 2.4/5 GHz and a few hundred metres rain itself
  attenuates very little (raindrop scattering matters above about 10 GHz), but wet foliage and surfaces can add
  a few dB, so conditions are recorded rather than guessed.
- **Session notes** (place, phone, band) and **result downloads** (CSV, JSON, SVG charts) for the report.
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
git clone https://github.com/azranazulku/rf-coverage-project.git
cd rf-coverage-project
bash deploy/install.sh
```

The script installs the packages, creates `.env` with a random **control PIN**, and enables the
`rf-web` and `rf-collector` services. It prints the PIN and the URLs at the end.
To update later: `bash deploy/update.sh` (pulls, refreshes the systemd units, restarts).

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
| GET | `/api/compare?session=&lat=&lon=&freq=&tx=` | – | Models vs. baselines, random and spatial CV |
| GET | `/api/learning-curve?session=&lat=&lon=&freq=&tx=` | – | Error vs. number of training points |
| GET | `/api/repeatability?session=` | – | Signal spread at static stops (noise floor) |
| GET | `/api/transfer?train=&test=&freq=&tx=` | – | Train on one session, test on another |
| GET | `/api/predict-grid?session=&model=` | – | Predicted signal on a grid (coverage map) |
| GET | `/api/export?format=csv\|geojson&session=` | – | Download |
| POST | `/api/sessions/start` | PIN | `{name, notes, reference_here}` |
| POST | `/api/sessions/stop` | PIN | Stop the active session |
| POST | `/api/sessions/<id>/reference` | PIN | `{lat, lon}` or `{here: true}` |
| POST | `/api/sessions/<id>/notes` | PIN | `{notes}` |
| POST | `/api/stops/start` | PIN | `{label}`: start a static stop in the active session |
| POST | `/api/stops/end` | PIN | End the static stop |
| DELETE | `/api/sessions/<id>` | PIN | Delete a session and its points |

PIN-protected calls send the PIN in the `X-Control-Token` header.

## Research question and methodology

*Status: system complete and verified on hardware; field measurements in progress. Results will be added here.*

**Is machine learning's advantage over classical propagation models real when it is evaluated fairly?**
Beating an untuned empirical formula is easy; the study therefore compares every model against a
fair baseline and under a strict test.

| Predictor | What it is |
|-----------|------------|
| Free-space path loss (FSPL) | Friis: the loss with nothing in the way; the physical best case. |
| COST-231 Hata | Extension of Okumura-Hata to 1500–2000 MHz; still an extrapolation at Wi-Fi. |
| Okumura-Hata | Fixed empirical formula, not tuned to the data. Fitted for 150–1500 MHz and 1–20 km, so at Wi-Fi frequencies and a few hundred metres it is an extrapolation. Predicted power = Tx power − path loss (Tx power configurable, 20 dBm by default); its bias is reported. |
| Log-distance (fitted) | Same physics, two parameters fitted to the data: `signal = A + B·log10(d)`. Reports the path-loss exponent `n = −B/10` (≈2 free space, 2.7–3.5 urban). **The fair baseline.** |
| Random Forest, Linear Regression, k-NN, Gradient Boosting | Machine-learning regressors from scikit-learn. |

- **Feature:** great-circle distance to the reference point only, so all predictors get the same information.
- **Random 5-fold cross-validation** and **spatial cross-validation** side by side. For the spatial
  scheme, positions are clustered with k-means and a whole cluster is held out at a time; neighbouring
  points are correlated, so random folds tend to flatter models that interpolate.
- **Learning curve** (`/api/learning-curve`, dashboard button): spatial-CV error against the number of
  training points (10, 20, 30, 50, …), 3 random subsets per size — *how many measurements are enough?*
- **Noise floor**: standing still at marked distances ("Hold here") gives the spread of repeated readings;
  a model whose RMSE is close to it is as good as the measurement allows.
- **Cross-session test**: train on one session and test on another, to see whether a model generalises
  beyond the place and day it was measured.
- Points with a weak GPS position (HDOP > 2.5 or < 4 satellites, configurable in `.env`) are excluded.
- `python3 src/ml_model.py <session_id> --curve` prints the same report in the terminal.

Limitations: one transmitter and one feature; consumer Wi-Fi RSSI is quantised and averaged by the
driver (a few dB of uncertainty); phone hotspots may adapt their transmit power.
Planned: LOS/NLOS and bearing features, more environments and transmitters.

## Project structure

```
src/        collector.py, server.py, app.py, db.py, gps.py, wifi.py, power.py, weather.py,
            ml_model.py, mock_data.py, config.py
templates/  index.html (dashboard), control.html (phone app)
static/     css, js, icons, manifest, vendored Leaflet
deploy/     systemd units, install.sh, install-units.sh, update.sh
tests/      pytest suite
docs/       field checklist
```

## Security

See [SECURITY.md](SECURITY.md). Real field data contains precise locations and is never committed.

## License

MIT — see [LICENSE](LICENSE). Leaflet and Leaflet.heat are BSD-2-Clause licensed (`static/vendor/`).
