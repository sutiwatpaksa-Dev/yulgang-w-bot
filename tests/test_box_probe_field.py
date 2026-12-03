"""Bugs the first real box run exposed (2026-12-03, 20 x Samsung SM-G981U):

1. the loose substring "efun" matched the system package `com.test.LTEfunctionality`, so a phone WITHOUT
   the game was reported as having it (WARN instead of FAIL);
2. a battery temperature of -200 (tenths of a degree: the phone could not read it) was printed as -20.0 C.
"""
from tests.box_fakes import FakeDevice, FakeAdb, FakeClock, load_tool

probe = load_tool("box_probe")


def run(devices, **kw):
    clock = FakeClock()
    fake = FakeAdb(probe, devices, clock)
    args = dict(adb_exe="adb", runner=fake, timer=clock, shots=3)
    args.update(kw)
    return probe.run_probe(**args), fake


def test_a_system_package_that_merely_contains_efun_is_not_the_game():
    assert probe.is_game_package("com.efun.aerxjhw.sea.ld")
    assert probe.is_game_package("com.efun.aerxjhw.sea")
    assert probe.is_game_package("com.foo.aerxjhw")
    assert probe.is_game_package("com.EFUN.upper")                 # case-insensitive vendor prefix
    for system in ("com.test.LTEfunctionality", "com.sec.android.app.efunction", "com.android.settings",
                   "org.example.defunct.app"):
        assert not probe.is_game_package(system), system


def test_a_phone_without_the_game_fails_even_with_a_system_package_containing_efun():
    dv = FakeDevice(packages=("com.android.settings", "com.test.LTEfunctionality"), activities={})
    res, _ = run({"SER": dv})
    d = res["devices"][0]
    assert d["packages_matching"] == []
    assert d["verdict"] == "FAIL"
    assert any("game not installed" in r for r in d["reasons"])


def test_an_unreadable_battery_temperature_is_unknown_not_a_number():
    for raw in ("-200", "-1", "0", "5000"):
        b = probe.parse_battery(f"  status: 3\n  level: 97\n  temperature: {raw}\n")
        assert b["temperature_c"] is None, raw
    assert probe.parse_battery("  temperature: 345\n")["temperature_c"] == 34.5
    assert probe.parse_battery("  temperature: 100\n")["temperature_c"] == 10.0     # a cold but real reading


def test_the_text_report_says_n_a_for_an_unknown_temperature():
    dv = FakeDevice(temp_tenths=-200)
    res, _ = run({"SER": dv})
    text = probe.render_text(res)
    assert "-20.0" not in text and "n/a" in text
    assert res["devices"][0]["verdict"] != "FAIL" or "temperature" not in " ".join(res["devices"][0]["reasons"])
