from wifi import parse_iw_link, parse_iwconfig

IW = """Connected to aa:bb:cc:dd:ee:ff (on wlan0)
\tSSID: AzraHotspot
\tfreq: 2437.0
\tRX: 1000 bytes (10 packets)
\tsignal: -57 dBm
\ttx bitrate: 72.2 MBit/s
"""

IWCONFIG = '''wlan0     IEEE 802.11  ESSID:"home-net"
          Mode:Managed  Frequency:5.18 GHz  Access Point: AA:BB:CC:DD:EE:FF
          Link Quality=50/70  Signal level=-60 dBm
'''


def test_iw_link():
    assert parse_iw_link(IW) == {"signal_dbm": -57, "ssid": "AzraHotspot", "freq_mhz": 2437}


def test_iw_not_connected():
    assert parse_iw_link("Not connected.") is None
    assert parse_iw_link("") is None


def test_iwconfig_fallback():
    assert parse_iwconfig(IWCONFIG) == {"signal_dbm": -60, "ssid": "home-net", "freq_mhz": 5180}
