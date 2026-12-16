"""Raspberry Pi power and temperature health.

Power banks often cannot deliver the 5.1 V / 3 A a Pi 4 wants. The Pi then
silently lowers its clock or even reboots. ``vcgencmd get_throttled`` reports
it as a bit mask:

    bit 0  under-voltage now          bit 16  under-voltage has occurred
    bit 1  ARM frequency capped now   bit 17  frequency capping has occurred
    bit 2  throttled now              bit 18  throttling has occurred
    bit 3  soft temperature limit now bit 19  soft temperature limit has occurred
"""

import shutil
import subprocess  # nosec B404
from pathlib import Path

THERMAL_ZONE = Path("/sys/class/thermal/thermal_zone0/temp")


def parse_throttled(output):
    """'throttled=0x50005' -> dict of flags, or None if it cannot be read."""
    if not output or "=" not in output:
        return None
    try:
        value = int(output.strip().split("=", 1)[1], 16)
    except ValueError:
        return None
    return {
        "undervoltage_now": bool(value & 0x1),
        "throttled_now": bool(value & 0x4) or bool(value & 0x2),
        "temp_limit_now": bool(value & 0x8),
        "undervoltage_since_boot": bool(value & 0x10000),
        "throttled_since_boot": bool(value & 0x40000) or bool(value & 0x20000),
    }


def read_temperature_c():
    try:
        return round(int(THERMAL_ZONE.read_text().strip()) / 1000, 1)
    except (OSError, ValueError):
        return None


def read_health():
    """Return {'temp_c', 'flags'} where flags may be None off a Raspberry Pi."""
    flags = None
    exe = shutil.which("vcgencmd")
    if exe:
        try:
            result = subprocess.run(  # nosec B603
                [exe, "get_throttled"], capture_output=True, text=True, timeout=3, check=False
            )
            flags = parse_throttled(result.stdout)
        except (OSError, subprocess.TimeoutExpired):
            flags = None
    return {"temp_c": read_temperature_c(), "flags": flags}
