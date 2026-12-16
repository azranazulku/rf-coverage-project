# Field checklist

## Before leaving home
- [ ] Power bank charged, USB-C cable for the Pi
- [ ] Arduino + GPS connected to the Pi (USB), GPS antenna attached
- [ ] Phone charged; hotspot name has no spaces or special characters
- [ ] Location chosen **outside** GPS-jammed areas, with open sky
- [ ] Control PIN saved on the phone (open `/control` once and start/stop a test session)

## On site
1. Turn on the phone hotspot. Leave the phone at a **fixed spot** — it is the signal source.
2. Power the Pi. After ~1 minute the phone shows 1 connected device.
3. Open the **RF Survey** app on the phone (`http://cleopatra.local:5000/control`).
4. Wait for **GPS fix: Yes** (can take a few minutes after a cold start).
5. Stand next to the phone, keep "Use my current GPS position as the reference point" ticked,
   enter a session name and tap **Start recording**.
6. Walk away slowly in different directions. Aim for 150-200 points; one point is taken per second.
7. Tap **Stop recording**.

## Back home
- Open the dashboard on the Mac (`http://cleopatra.local:5000`), pick the session,
  run **Compare**, export CSV/GeoJSON for the report.
- Do not commit exported files: they contain real coordinates.

## Troubleshooting
| Symptom | Likely cause |
|---------|--------------|
| "collector offline" | `sudo systemctl status rf-collector` / `journalctl -u rf-collector -n 50` |
| "GPS not connected" | Arduino USB cable; check `ls /dev/ttyUSB*` |
| Satellites visible, no fix, SNR < 30 | Indoors, poor sky view, or a GPS jammer nearby |
| Signal shows "no Wi-Fi" | The Pi is not connected to the hotspot: `nmcli connection show` |
| Page does not open on the phone | Phone and Pi must be on the same network (the hotspot) |
