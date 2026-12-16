from power import parse_throttled


def test_parse_throttled():
    assert parse_throttled("throttled=0x0") == {
        "undervoltage_now": False, "throttled_now": False, "temp_limit_now": False,
        "undervoltage_since_boot": False, "throttled_since_boot": False}
    flags = parse_throttled("throttled=0x50005")
    assert flags["undervoltage_now"] and flags["throttled_now"] and flags["undervoltage_since_boot"]
    assert parse_throttled("") is None and parse_throttled("garbage") is None
