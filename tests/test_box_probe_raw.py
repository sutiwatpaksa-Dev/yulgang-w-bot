"""Raw (uncompressed) screencap measurement. The first real box run showed ~1.3 s per PNG screencap on
1080x2400 Samsung phones (the phone compresses every PNG itself); `adb exec-out screencap` without -p
sends raw pixels and may be much faster. The probe measures both (read-only)."""
import struct

import pytest

from tests.box_fakes import FakeAdb, FakeClock, FakeDevice, load_tool

probe = load_tool("box_probe")


def run(devices, **kw):
    clock = FakeClock()
    fake = FakeAdb(probe, devices, clock)
    args = dict(adb_exe="adb", runner=fake, timer=clock, shots=3)
    args.update(kw)
    return probe.run_probe(**args), fake


def raw_blob(w, h, header=16):
    head = struct.pack("<III", w, h, 1) + (b"\x00\x00\x00\x00" if header == 16 else b"")
    return head + bytes(w * h * 4)


def test_whitelist_allows_exactly_the_raw_capture_form():
    probe.check_argv(["adb", "-s", "S1", "exec-out", "screencap"])
    for bad in (["adb", "-s", "S1", "exec-out", "screencap", "-x"],
                ["adb", "-s", "S1", "exec-out", "screencap", "-p", "extra"],
                ["adb", "-s", "S1", "exec-out", "screenrecord"]):
        with pytest.raises(probe.WhitelistError):
            probe.check_argv(bad)


@pytest.mark.parametrize("header", [12, 16])
def test_raw_header_is_recognised_for_both_android_header_sizes(header):
    assert probe.parse_raw_header(raw_blob(40, 30, header)) == (40, 30, header)


def test_a_raw_blob_with_the_wrong_length_or_nonsense_size_is_rejected():
    assert probe.parse_raw_header(raw_blob(40, 30)[:-5]) is None
    assert probe.parse_raw_header(b"not pixels") is None
    assert probe.parse_raw_header(struct.pack("<III", 0, 30, 1) + bytes(16)) is None


def test_the_probe_reports_raw_capture_stats_next_to_the_png_ones():
    res, _ = run({"S": FakeDevice(screencap_size=(160, 90), screencap_ms=100.0, raw_ms=20.0)}, raw_shots=2)
    d = res["devices"][0]
    raw = d["screencap_raw"]
    assert raw["ok_count"] == 2 and (raw["width"], raw["height"]) == (160, 90)
    assert raw["avg_ms"] < d["screencap"]["avg_ms"]
    assert d["screencap_raw"]["header"] == 16


def test_a_phone_that_cannot_do_raw_capture_is_not_penalised():
    res, _ = run({"S": FakeDevice(screencap_size=(160, 90), raw_supported=False)}, raw_shots=2)
    d = res["devices"][0]
    assert d["screencap_raw"]["ok_count"] == 0
    assert d["verdict"] == "PASS"
    assert not any("raw" in r for r in d["reasons"])


def test_the_text_report_says_when_raw_is_much_faster():
    res, _ = run({"S": FakeDevice(screencap_size=(160, 90), screencap_ms=1300.0, raw_ms=300.0)}, raw_shots=2)
    text = probe.render_text(res)
    assert "screencap raw" in text
    assert "raw capture is faster" in text


def test_raw_shots_zero_skips_the_raw_series_entirely():
    res, fake = run({"S": FakeDevice(screencap_size=(160, 90))}, raw_shots=0)
    assert res["devices"][0]["screencap_raw"] is None
    assert ["-s", "S", "exec-out", "screencap"] not in [c[1:] for c in fake.calls]
