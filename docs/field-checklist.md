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

### Repeatability test (noise floor), about 5 minutes
1. Start a separate session, e.g. "Repeatability 1".
2. At 5, 10, 20 and 50 m from the phone (pace it or use a tape), type the distance as the label,
   tap **Hold here**, stand still about 30 s, then **Done, move on**.
3. On the dashboard pick the session and press **Analyse static stops**. The pooled spread is the noise floor.

### Watch the Raspberry Pi card
- **Power: Under-voltage!** The power bank sags: use a 3 A bank and a short, thick cable, or the Pi slows down and may reboot.
- **CPU temperature above 70 °C**: keep the Pi out of direct sun.

## Back home
- Open the dashboard on the Mac (`http://cleopatra.local:5000`), pick the session,
  run **Compare** and **How many points are enough?**, then **Download results** (CSV, JSON, SVG).
- With two or more walks, run the **Cross-session test** (train on one, test on the other).
- Add notes to the session if you did not at the start (**Edit notes**).
- Do not commit exported files: they contain real coordinates.

## Troubleshooting
| Symptom | Likely cause |
|---------|--------------|
| "collector offline" | `sudo systemctl status rf-collector` / `journalctl -u rf-collector -n 50` |
| "GPS not connected" | Arduino USB cable; check `ls /dev/ttyUSB*` |
| Satellites visible, no fix, SNR < 30 | Indoors, poor sky view, or a GPS jammer nearby |
| Signal shows "no Wi-Fi" | The Pi is not connected to the hotspot: `nmcli connection show` |
| Page does not open on the phone | Phone and Pi must be on the same network (the hotspot) |
