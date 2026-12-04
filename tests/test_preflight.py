"""Preflight (box roadmap plan D): read-only checks of one device before the bot may start.
A fake runner replaces adb: no test touches a real device."""
from types import SimpleNamespace

import pytest

from bot import preflight
from bot.config import BotConfig
from bot.preflight import Check, run_preflight

SERIAL = "RFCN20FV5CF"
PKG = "com.efun.aerxjhw.sea.ld"


def cfg_(**kw):
    kw.setdefault("adb_serial", SERIAL)
    kw.setdefault("adb_path", "adb")
    return BotConfig(ldplayer_path=r"D:\LD", mode="level", **kw)


class FakeAdb:
    """Answers by the tail of argv; records every argv it was given."""

    def __init__(self, devices=f"List of devices attached\n{SERIAL}\tdevice\n",
                 wm="Physical size: 1080x2400\nOverride size: 900x1600\n",
                 stay="7\n", timeout="2147483647\n",
                 package=f"Packages:\n  Package [{PKG}] (abc):\n    versionName=1.0.21.0\n",
                 fail=()):
        self.answers = {"devices": devices, "wm": wm, "stay_on_while_plugged_in": stay,
                        "screen_off_timeout": timeout, "package": package}
        self.fail, self.calls = set(fail), []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        key = ("devices" if argv[1:] == ["devices"] else
               "wm" if "wm" in argv else
               "stay_on_while_plugged_in" if "stay_on_while_plugged_in" in argv else
               "screen_off_timeout" if "screen_off_timeout" in argv else
               "package" if "package" in argv else "?")
        if key in self.fail:
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout=self.answers[key])


def by_name(checks):
    return {c.name: c for c in checks}


def test_all_good_physical_device_is_ready():
    res = run_preflight(cfg_(), FakeAdb())
    assert res.ready is True
    assert [c.ok for c in res.checks] == [True] * len(res.checks)
    assert {"device", "screen_size", "stay_awake", "game"} <= set(by_name(res.checks))


@pytest.mark.parametrize("devices,why", [
    ("List of devices attached\n", "not_listed"),
    (f"List of devices attached\n{SERIAL}\tunauthorized\n", "unauthorized"),
    (f"List of devices attached\n{SERIAL}\toffline\n", "offline"),
])
def test_device_must_be_in_state_device(devices, why):
    res = run_preflight(cfg_(), FakeAdb(devices=devices))
    c = by_name(res.checks)["device"]
    assert res.ready is False and c.ok is False and c.reason == why


def test_nothing_else_runs_when_the_device_is_missing():
    adb = FakeAdb(devices="List of devices attached\n")
    run_preflight(cfg_(), adb)
    assert all(a[1:] == ["devices"] for a in adb.calls)


@pytest.mark.parametrize("wm,ok", [
    ("Physical size: 1080x2400\nOverride size: 900x1600\n", True),   # override wins, portrait 16:9
    ("Physical size: 1600x900\n", True),
    ("Physical size: 1080x2400\n", False),                            # 20:9, no override
    ("Physical size: 1080x2400\nOverride size: 1600x900\n", True),
    ("garbage", None),                                                # unreadable != failing
])
def test_screen_size_must_be_16_9(wm, ok):
    c = by_name(run_preflight(cfg_(), FakeAdb(wm=wm)).checks)["screen_size"]
    assert c.ok is ok
    if not ok:
        assert c.reason in ("not_16_9", "unreadable")


@pytest.mark.parametrize("stay,timeout,ok", [
    ("7\n", "2147483647\n", True),
    ("0\n", "2147483647\n", False),   # sleeps while plugged in
    ("null\n", "2147483647\n", False),
    ("7\n", "60000\n", False),        # screen turns off after 60 s
    ("7\n", "garbage\n", None),
])
def test_stay_awake_is_required_on_physical_devices(stay, timeout, ok):
    c = by_name(run_preflight(cfg_(), FakeAdb(stay=stay, timeout=timeout)).checks)["stay_awake"]
    assert c.ok is ok


def test_emulators_skip_the_stay_awake_check_and_never_send_settings_commands():
    adb = FakeAdb(devices="List of devices attached\n127.0.0.1:5559\tdevice\n")
    res = run_preflight(cfg_(adb_serial="", adb_port=5559), adb)
    assert "stay_awake" not in by_name(res.checks)
    assert not any("settings" in a for a in adb.calls)


def test_game_must_be_installed_and_version_is_reported():
    res = run_preflight(cfg_(), FakeAdb())
    g = by_name(res.checks)["game"]
    assert g.ok is True and g.detail == "1.0.21.0"
    res = run_preflight(cfg_(), FakeAdb(package="Unable to find package\n"))
    g = by_name(res.checks)["game"]
    assert res.ready is False and g.ok is False and g.reason == "not_installed"


def test_an_unreadable_answer_makes_the_check_unknown_not_ready():
    res = run_preflight(cfg_(), FakeAdb(fail={"wm"}))
    c = by_name(res.checks)["screen_size"]
    assert c.ok is None and c.reason == "unreadable" and res.ready is False


def test_only_read_only_commands_are_ever_sent():
    adb = FakeAdb()
    run_preflight(cfg_(), adb)
    for argv in adb.calls:
        assert argv[0] == "adb"
        tail = argv[1:] if argv[1] != "-s" else argv[3:]
        assert tail[0] in ("devices", "shell"), argv
        if tail[0] == "shell":
            assert tuple(tail[1:3]) in {("wm", "size"), ("settings", "get"),
                                        ("dumpsys", "package")}, argv


def test_text_report_has_a_fixed_shape_and_no_raw_device_output():
    res = run_preflight(cfg_(), FakeAdb())
    text = preflight.render(res)
    assert text.splitlines()[0] == "READY"
    assert "screen_size" in text and "RFCN" not in text and "1080x2400" not in text


def test_not_ready_report_lists_the_reasons():
    res = run_preflight(cfg_(), FakeAdb(wm="Physical size: 1080x2400\n"))
    text = preflight.render(res)
    assert text.splitlines()[0] == "NOT READY" and "not_16_9" in text


def test_check_is_a_plain_value():
    assert Check("x", True) == Check("x", True, "", "")
