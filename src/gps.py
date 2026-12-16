"""NMEA parsing for the u-blox NEO-6M (relayed by the Arduino over USB serial).

Only two sentence types matter here:
  * GGA - position fix, number of satellites used, HDOP
  * GSV - satellites in view and their signal-to-noise ratio (SNR)

GSV is what tells you "the module sees satellites but cannot fix",
which is exactly what a GPS jammer looks like in the field.
"""

from dataclasses import dataclass, field


def checksum_ok(sentence):
    """Validate the ``*hh`` checksum. Sentences without one are rejected."""
    sentence = sentence.strip()
    if not sentence.startswith("$") or "*" not in sentence:
        return False
    body, _, given = sentence[1:].partition("*")
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    try:
        return calc == int(given[:2], 16)
    except ValueError:
        return False


def _coord(raw, hemisphere, deg_digits):
    if not raw or len(raw) <= deg_digits:
        return None
    value = float(raw[:deg_digits]) + float(raw[deg_digits:]) / 60
    if hemisphere in ("S", "W"):
        value = -value
    return value


def parse_gga(sentence):
    """Return a dict with fix data, or None if the sentence is not a usable GGA.

    ``fix`` is False when the receiver reports quality 0 (no fix).
    """
    if not checksum_ok(sentence):
        return None
    parts = sentence.split("*")[0].split(",")
    if len(parts) < 9 or not parts[0].endswith("GGA"):
        return None
    try:
        quality = int(parts[6] or 0)
        satellites = int(parts[7]) if parts[7] else 0
        hdop = float(parts[8]) if parts[8] else None
        if quality == 0:
            return {"fix": False, "lat": None, "lon": None,
                    "satellites": satellites, "hdop": hdop}
        lat = _coord(parts[2], parts[3], 2)
        lon = _coord(parts[4], parts[5], 3)
    except ValueError:
        return None
    if lat is None or lon is None:
        return None
    return {"fix": True, "lat": lat, "lon": lon, "satellites": satellites, "hdop": hdop}


def parse_gsv(sentence):
    """Return (satellites_in_view, [snr, ...]) for one GSV sentence, or None."""
    if not checksum_ok(sentence):
        return None
    parts = sentence.split("*")[0].split(",")
    if len(parts) < 4 or not parts[0].endswith("GSV"):
        return None
    try:
        in_view = int(parts[3] or 0)
    except ValueError:
        return None
    snrs = []
    # Each satellite block: PRN, elevation, azimuth, SNR (starting at index 4)
    for i in range(7, len(parts), 4):
        try:
            if parts[i]:
                snrs.append(int(parts[i]))
        except ValueError:
            continue
    return in_view, snrs


@dataclass
class GpsState:
    """Latest known receiver state, updated sentence by sentence."""

    fix: bool = False
    lat: float = None
    lon: float = None
    satellites: int = 0
    hdop: float = None
    in_view: int = 0
    max_snr: int = None
    _cycle_snrs: list = field(default_factory=list)

    def update(self, sentence):
        """Feed one NMEA line. Returns True when a GGA (new fix epoch) was parsed."""
        sentence = sentence.strip()
        tag = sentence[3:6] if len(sentence) > 6 else ""
        if tag == "GGA":
            gga = parse_gga(sentence)
            if gga is None:
                return False
            self.fix = gga["fix"]
            self.lat = gga["lat"]
            self.lon = gga["lon"]
            self.satellites = gga["satellites"]
            self.hdop = gga["hdop"]
            return True
        if tag == "GSV":
            gsv = parse_gsv(sentence)
            if gsv is None:
                return False
            in_view, snrs = gsv
            parts = sentence.split(",")
            msg_num = parts[2] if len(parts) > 2 else "1"
            if msg_num == "1":
                self._cycle_snrs = []
            self._cycle_snrs.extend(snrs)
            self.in_view = in_view
            self.max_snr = max(self._cycle_snrs) if self._cycle_snrs else None
        return False

    def as_dict(self):
        return {
            "fix": self.fix,
            "lat": self.lat,
            "lon": self.lon,
            "satellites": self.satellites,
            "hdop": self.hdop,
            "in_view": self.in_view,
            "max_snr": self.max_snr,
        }
