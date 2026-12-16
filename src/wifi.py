"""Read the received signal strength of the Wi-Fi network wlan0 is connected to.

Uses ``iw dev <iface> link`` (always present on Raspberry Pi OS) and falls
back to ``iwconfig`` (package ``wireless-tools``). Commands are run with a
fixed argument list, never through a shell.
"""

import re
import shutil
import subprocess  # nosec B404

_IW_SSID = re.compile(r"^\s*SSID:\s*(.+)$", re.MULTILINE)
_IW_FREQ = re.compile(r"^\s*freq:\s*([\d.]+)", re.MULTILINE)
_IW_SIGNAL = re.compile(r"^\s*signal:\s*(-?\d+)\s*dBm", re.MULTILINE)

_IWC_SIGNAL = re.compile(r"Signal level=(-?\d+)\s*dBm")
_IWC_SSID = re.compile(r'ESSID:"([^"]*)"')
_IWC_FREQ = re.compile(r"Frequency:([\d.]+)\s*GHz")


def parse_iw_link(output):
    if not output or "Not connected" in output:
        return None
    signal = _IW_SIGNAL.search(output)
    if not signal:
        return None
    ssid = _IW_SSID.search(output)
    freq = _IW_FREQ.search(output)
    return {
        "signal_dbm": int(signal.group(1)),
        "ssid": ssid.group(1).strip() if ssid else None,
        "freq_mhz": int(float(freq.group(1))) if freq else None,
    }


def parse_iwconfig(output):
    if not output:
        return None
    signal = _IWC_SIGNAL.search(output)
    if not signal:
        return None
    ssid = _IWC_SSID.search(output)
    freq = _IWC_FREQ.search(output)
    return {
        "signal_dbm": int(signal.group(1)),
        "ssid": ssid.group(1) if ssid else None,
        "freq_mhz": int(round(float(freq.group(1)) * 1000)) if freq else None,
    }


def _run(args):
    exe = shutil.which(args[0])
    if exe is None:
        return None
    try:
        # Absolute executable path and fixed arguments.
        result = subprocess.run(  # nosec B603
            [exe, *args[1:]], capture_output=True, text=True, timeout=3, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout


def read_link(iface="wlan0"):
    """Return {'signal_dbm', 'ssid', 'freq_mhz'} or None when not connected."""
    info = parse_iw_link(_run(["iw", "dev", iface, "link"]))
    if info is None:
        info = parse_iwconfig(_run(["iwconfig", iface]))
    return info
