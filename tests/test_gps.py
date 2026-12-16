from gps import GpsState, checksum_ok, parse_gga, parse_gsv


def with_checksum(body):
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return f"${body}*{cs:02X}"


GGA_FIX = with_checksum("GPGGA,123519,3955.5000,N,03250.2200,E,1,08,0.9,545.4,M,46.9,M,,")
GGA_NOFIX = with_checksum("GPGGA,123519,,,,,0,00,99.99,,,,,,")


def test_checksum():
    assert checksum_ok(GGA_FIX)
    assert not checksum_ok(GGA_FIX[:-2] + "00")
    assert not checksum_ok("$GPGGA,no,checksum")


def test_gga_fix():
    r = parse_gga(GGA_FIX)
    assert r["fix"] is True
    assert abs(r["lat"] - (39 + 55.5 / 60)) < 1e-9
    assert abs(r["lon"] - (32 + 50.22 / 60)) < 1e-9
    assert r["satellites"] == 8 and r["hdop"] == 0.9


def test_gga_southern_western():
    r = parse_gga(with_checksum("GPGGA,1,3300.0000,S,07000.0000,W,1,05,1.2,0,M,0,M,,"))
    assert r["lat"] == -33.0 and r["lon"] == -70.0


def test_gga_no_fix_and_garbage():
    assert parse_gga(GGA_NOFIX)["fix"] is False
    assert parse_gga(with_checksum("GPGGA,1,2")) is None  # too short: must not crash
    assert parse_gga("garbage") is None


def test_gsv_and_state():
    s = GpsState()
    s.update(with_checksum("GPGSV,2,1,07,01,40,083,25,02,17,308,27,03,07,344,,04,22,228,24"))
    s.update(with_checksum("GPGSV,2,2,07,05,10,100,21,06,15,200,,07,30,250,26"))
    assert s.in_view == 7 and s.max_snr == 27
    assert parse_gsv("$GPGSV,bad*00") is None
    assert s.update(GGA_FIX) is True and s.fix
