"""tools/box_probe.py: read-only probe of a box of real phones. Fake runner only (no adb, no device)."""
import json
from pathlib import Path

import pytest

from tests.box_fakes import FakeAdb, FakeClock, FakeDevice, load_tool, png_bytes

probe = load_tool("box_probe")


def make(devices, **kw):
    clock = FakeClock()
    fake = FakeAdb(probe, devices, clock)
    return fake, clock


def run(devices, **kw):
    fake, clock = make(devices)
    args = dict(adb_exe="adb", runner=fake, timer=clock, shots=3)
    args.update(kw)
    return probe.run_probe(**args), fake


def dev_by(res, serial):
    return next(d for d in res["devices"] if d["serial"] == serial)


# ---- whitelist ---------------------------------------------------------------------------------

ALLOWED = [
    ["adb", "devices"],
    ["adb", "version"],
    ["adb", "-s", "SER1", "shell", "getprop", "ro.product.cpu.abi"],
    ["adb", "-s", "SER1", "shell", "wm", "size"],
    ["adb", "-s", "SER1", "shell", "wm", "density"],
    ["adb", "-s", "SER1", "shell", "pm", "list", "packages"],
    ["adb", "-s", "SER1", "shell", "cmd", "package", "resolve-activity", "--brief", "com.efun.aerxjhw.sea.ld"],
    ["adb", "-s", "SER1", "shell", "dumpsys", "battery"],
    ["adb", "-s", "SER1", "shell", "dumpsys", "window"],
    ["adb", "-s", "SER1", "shell", "settings", "get", "global", "stay_on_while_plugged_in"],
    ["adb", "-s", "SER1", "shell", "settings", "get", "system", "screen_off_timeout"],
    ["adb", "-s", "192.168.1.50:5555", "exec-out", "screencap", "-p"],
    ["adb", "-s", "SER1", "exec-out", "screencap"],             # raw capture (speed comparison)
]

FORBIDDEN = [
    ["adb", "-s", "SER1", "shell", "input", "tap", "1", "2"],
    ["adb", "-s", "SER1", "shell", "input", "keyevent", "26"],
    ["adb", "-s", "SER1", "reboot"],
    ["adb", "-s", "SER1", "shell", "reboot"],
    ["adb", "-s", "SER1", "install", "x.apk"],
    ["adb", "-s", "SER1", "uninstall", "com.x"],
    ["adb", "-s", "SER1", "shell", "rm", "-rf", "/sdcard"],
    ["adb", "-s", "SER1", "shell", "settings", "put", "global", "stay_on_while_plugged_in", "3"],
    ["adb", "-s", "SER1", "shell", "wm", "size", "1600x900"],
    ["adb", "-s", "SER1", "shell", "wm", "size", "reset"],
    ["adb", "-s", "SER1", "shell", "wm", "density", "240"],
    ["adb", "-s", "SER1", "shell", "am", "start", "-n", "a/b"],
    ["adb", "-s", "SER1", "shell", "svc", "wifi", "disable"],
    ["adb", "-s", "SER1", "shell", "su", "-c", "id"],
    ["adb", "-s", "SER1", "shell", "getprop", "ro.x;reboot"],
    ["adb", "-s", "SER1", "shell", "getprop"],
    ["adb", "-s", "SER1", "shell", "pm", "list", "packages", "-f"],
    ["adb", "-s", "SER1", "shell", "dumpsys", "battery", "set", "level", "5"],
    ["adb", "-s", "SER1", "shell", "settings", "get", "global", "x; reboot"],
    ["adb", "-s", "SER1", "shell", "cmd", "package", "resolve-activity", "--brief", "a b"],
    ["adb", "-s", "SER1", "exec-out", "screencap", "-x"],       # (plain `exec-out screencap` = raw capture is allowed now)
    ["adb", "-s", "SER1", "exec-out", "cat", "/sdcard/x"],
    ["adb", "-s", "SER1", "shell", "screencap", "-p", "/sdcard/x.png"],
    ["adb", "-s", "SER1", "push", "a", "b"],
    ["adb", "-s", "SER1", "pull", "a", "b"],
    ["adb", "connect", "1.2.3.4"],
    ["adb", "kill-server"],
    ["adb", "devices", "-l"],
    ["adb", "-s", "SER1"],
    ["adb", "-s", "bad serial", "shell", "wm", "size"],
    ["adb", "shell", "wm", "size"],
    ["adb"],
    [],
]


@pytest.mark.parametrize("argv", ALLOWED)
def test_whitelist_allows_the_documented_forms(argv):
    probe.check_argv(argv)


@pytest.mark.parametrize("argv", FORBIDDEN)
def test_whitelist_rejects_everything_else(argv):
    with pytest.raises(probe.WhitelistError):
        probe.check_argv(argv)


def test_adb_wrapper_raises_before_the_runner_sees_a_forbidden_call():
    seen = []
    adb = probe.Adb("adb", lambda a, t: seen.append(a), FakeClock())
    with pytest.raises(probe.WhitelistError):
        adb.call(["-s", "S", "shell", "input", "tap", "1", "2"])
    assert seen == []


def test_every_call_a_full_probe_makes_passes_the_whitelist():
    res, fake = run({"SERA": FakeDevice(), "SERB": FakeDevice(state="unauthorized")}, parallel=2)
    assert fake.calls
    for argv in fake.calls:
        probe.check_argv(argv)


# ---- png header ---------------------------------------------------------------------------------

def test_png_header_parsing():
    assert probe.parse_png_header(png_bytes(1600, 900)) == (1600, 900)
    assert probe.parse_png_header(png_bytes(1080, 2400)) == (1080, 2400)
    assert probe.parse_png_header(b"") is None
    assert probe.parse_png_header(b"not a png at all, but long enough to hold a header....") is None
    assert probe.parse_png_header(png_bytes(10, 10)[:20]) is None
    bad = bytearray(png_bytes(10, 10))
    bad[12:16] = b"XXXX"
    assert probe.parse_png_header(bytes(bad)) is None


# ---- parsers ------------------------------------------------------------------------------------

def test_parse_devices_lists_states():
    text = ("List of devices attached\n* daemon started successfully\nSER1\tdevice\nSER2\tunauthorized\n"
            "SER3\toffline\n192.168.1.9:5555\tdevice\n\n")
    assert probe.parse_devices(text) == [("SER1", "device"), ("SER2", "unauthorized"),
                                         ("SER3", "offline"), ("192.168.1.9:5555", "device")]


def test_parse_wm_size_and_density():
    s = probe.parse_wm_size("Physical size: 1080x2400\nOverride size: 1600x900\n")
    assert s == {"physical": (1080, 2400), "override": (1600, 900)}
    assert probe.parse_wm_size("Physical size: 1080x2400\n") == {"physical": (1080, 2400), "override": None}
    assert probe.parse_wm_size("garbage") == {"physical": None, "override": None}
    assert probe.parse_wm_density("Physical density: 480\nOverride density: 240\n") == \
        {"physical": 480, "override": 240}


def test_parse_battery():
    b = probe.parse_battery("  USB powered: true\n  AC powered: false\n  status: 2\n  level: 55\n"
                            "  temperature: 421\n")
    assert b["level"] == 55 and b["status"] == "charging" and b["temperature_c"] == 42.1
    assert b["usb_powered"] is True and b["ac_powered"] is False
    assert probe.parse_battery("nothing")["temperature_c"] is None


def test_parse_resolve_activity():
    out = "priority=0 x\ncom.a.b/.MainActivity\n"
    assert probe.parse_resolve_activity(out, "com.a.b") == "com.a.b.MainActivity"
    out = "priority=0 x\ncom.a.b/com.c.Main\n"
    assert probe.parse_resolve_activity(out, "com.a.b") == "com.c.Main"
    assert probe.parse_resolve_activity("No activity found\n", "com.a.b") is None


def test_aspect_16_9_tolerance():
    assert probe.is_16_9(1600, 900) and probe.is_16_9(900, 1600) and probe.is_16_9(1920, 1080)
    assert probe.is_16_9(1600, 905)
    assert not probe.is_16_9(1080, 2400) and not probe.is_16_9(2400, 1080)


# ---- a normal device ----------------------------------------------------------------------------

def test_normal_device_passes_and_collects_everything():
    res, fake = run({"SER_OK": FakeDevice()})
    d = dev_by(res, "SER_OK")
    assert d["state"] == "device" and d["probed"] is True
    assert d["model"] == "SM-TEST1" and d["brand"] == "testbrand"
    assert d["android"] == {"release": "13", "sdk": "33"}
    assert d["abi"] == "arm64-v8a" and "arm64-v8a" in d["abilist"]
    scr = d["screen"]
    assert scr["physical"] == "1080x2400" and scr["override"] == "1600x900" and scr["effective"] == "1600x900"
    assert scr["is_16_9"] is True and scr["orientation"] == "landscape"
    assert d["density"] == {"physical": 480, "override": 240}
    assert d["packages_matching"] == ["com.efun.aerxjhw.sea.ld"] and d["has_default_package"] is True
    assert d["activities"] == {"com.efun.aerxjhw.sea.ld": "com.efun.lqs.android.MainActivity"}
    assert d["battery"]["level"] == 87 and d["battery"]["temperature_c"] == 31.0
    assert d["stay_awake"]["ok"] is True and d["stay_awake"]["screen_off_timeout_ms"] == 1800000
    cap = d["screencap"]
    assert cap["ok_count"] == 3 and cap["fail_count"] == 0
    assert cap["width"] == 1600 and cap["height"] == 900
    assert cap["min_ms"] == cap["avg_ms"] == cap["max_ms"] == pytest.approx(0.4 * 1000, rel=0.01)
    assert d["verdict"] == "PASS" and d["reasons"] == []


def test_default_shots_is_five():
    fake, clock = make({"SER_OK": FakeDevice()})
    res = probe.run_probe("adb", fake, clock)
    assert res["devices"][0]["screencap"]["ok_count"] == 5


def test_only_android_package_matches_are_the_efun_ones():
    dv = FakeDevice(packages=("com.efun.other", "com.foo.aerxjhw", "com.sec.android", "com.EFUN.upper"),
                    activities={})
    res, _ = run({"S": dv})
    assert res["devices"][0]["packages_matching"] == ["com.efun.other", "com.foo.aerxjhw", "com.EFUN.upper"]


# ---- states -------------------------------------------------------------------------------------

def test_unauthorized_device_is_recorded_skipped_and_fails():
    res, fake = run({"SER_UN": FakeDevice(state="unauthorized"), "SER_OK": FakeDevice()})
    d = dev_by(res, "SER_UN")
    assert d["state"] == "unauthorized" and d["probed"] is False
    assert d["verdict"] == "FAIL" and any("unauthorized" in r for r in d["reasons"])
    assert not any(c[1:3] == ["-s", "SER_UN"] for c in fake.calls)   # nothing was sent to it
    assert dev_by(res, "SER_OK")["verdict"] == "PASS"


def test_offline_device_fails_without_traffic():
    res, fake = run({"SER_OFF": FakeDevice(state="offline")})
    d = res["devices"][0]
    assert d["verdict"] == "FAIL" and any("offline" in r for r in d["reasons"])
    assert [c for c in fake.calls if "-s" in c] == []


# ---- verdict rules ------------------------------------------------------------------------------

def test_game_not_installed_fails():
    res, _ = run({"S": FakeDevice(packages=("com.android.settings",), activities={})})
    d = res["devices"][0]
    assert d["packages_matching"] == [] and d["has_default_package"] is False
    assert d["verdict"] == "FAIL" and any("not installed" in r for r in d["reasons"])


def test_other_package_warns_with_config_lines():
    dv = FakeDevice(packages=("com.efun.aerxjhw.sea",),
                    activities={"com.efun.aerxjhw.sea": "com.efun.aerxjhw.sea/.GameActivity"})
    res, _ = run({"S": dv})
    d = res["devices"][0]
    assert d["has_default_package"] is False and d["verdict"] == "WARN"
    assert d["suggested"] == {"package": "com.efun.aerxjhw.sea", "activity": "com.efun.aerxjhw.sea.GameActivity"}
    assert any("package" in r for r in d["reasons"])
    assert 'package: "com.efun.aerxjhw.sea"' in d["hints"]
    assert 'activity: "com.efun.aerxjhw.sea.GameActivity"' in d["hints"]


def test_non_16_9_warns_and_prints_the_commands_as_not_run():
    dv = FakeDevice(override=None, density_override=None, screencap_size=(1080, 2400))
    res, fake = run({"SER_TALL": dv})
    d = res["devices"][0]
    assert d["screen"]["is_16_9"] is False and d["verdict"] == "WARN"
    assert any("16:9" in r for r in d["reasons"])
    assert "adb -s SER_TALL shell wm size 1600x900" in d["hints"]
    assert "adb -s SER_TALL shell wm density 240" in d["hints"]
    text = probe.render_text(res)
    assert "NOT run by this tool" in text
    # and indeed no wm size/density with an argument was sent
    assert not any(c[-3:-1] == ["wm", "size"] for c in fake.calls)


def test_hot_battery_warns():
    res, _ = run({"S": FakeDevice(temp_tenths=455)})
    d = res["devices"][0]
    assert d["battery"]["temperature_c"] == 45.5
    assert d["verdict"] == "WARN" and any("temperature" in r for r in d["reasons"])


def test_battery_exactly_42_is_fine():
    res, _ = run({"S": FakeDevice(temp_tenths=420)})
    assert res["devices"][0]["verdict"] == "PASS"


def test_stay_awake_off_warns():
    res, _ = run({"S": FakeDevice(stay_on="0")})
    d = res["devices"][0]
    assert d["stay_awake"]["ok"] is False and d["verdict"] == "WARN"
    assert any("stay" in r.lower() for r in d["reasons"])


def test_slow_screencap_warns():
    res, _ = run({"S": FakeDevice(screencap_ms=1.8)})
    d = res["devices"][0]
    assert d["screencap"]["avg_ms"] == pytest.approx(1800, rel=0.01)
    assert d["verdict"] == "WARN" and any("1500" in r for r in d["reasons"])


def test_screencap_total_failure_fails():
    dv = FakeDevice(screencap_script={1: "fail", 2: "garbage", 3: "timeout"})
    res, _ = run({"S": dv})
    d = res["devices"][0]
    assert d["screencap"]["ok_count"] == 0 and d["screencap"]["fail_count"] == 3
    assert d["verdict"] == "FAIL" and any("screencap" in r for r in d["reasons"])
    errs = [s["error"] for s in d["screencap"]["shots"]]
    assert all(errs) and "timeout" in errs[2]


def test_screencap_partial_failure_is_counted_but_not_a_fail():
    res, _ = run({"S": FakeDevice(screencap_script={2: "garbage"})})
    d = res["devices"][0]
    assert d["screencap"]["ok_count"] == 2 and d["screencap"]["fail_count"] == 1
    assert d["verdict"] != "FAIL"


def test_command_timeout_is_recorded_not_raised():
    res, _ = run({"S": FakeDevice(prop_timeout=True)})
    d = res["devices"][0]
    assert d["model"] is None and d["errors"]
    assert d["verdict"] in ("PASS", "WARN")   # a missing model alone is not a verdict reason


def test_adb_missing_is_reported():
    fake = FakeAdb(probe, {}, FakeClock(), adb_ok=False)
    with pytest.raises(probe.AdbNotFound):
        probe.run_probe("adb", fake, FakeClock())


# ---- parallel -----------------------------------------------------------------------------------

def test_parallel_test_default_is_min_4_count():
    devs = {f"S{i}": FakeDevice() for i in range(6)}
    res, _ = run(devs)
    assert res["parallel"]["devices"] == 4
    res, _ = run({"S0": FakeDevice(), "S1": FakeDevice()})
    assert res["parallel"]["devices"] == 2


def test_parallel_k_and_single_device_skips():
    devs = {f"S{i}": FakeDevice() for i in range(5)}
    res, _ = run(devs, parallel=3)
    assert res["parallel"]["devices"] == 3 and res["parallel"]["ran"] is True
    for s in ("S0", "S1", "S2"):
        assert dev_by(res, s)["parallel"]["failures"] == 0
        assert dev_by(res, s)["parallel"]["avg_ms"] == pytest.approx(400, rel=0.01)
    assert dev_by(res, "S4")["parallel"] is None
    res, _ = run({"S0": FakeDevice()})
    assert res["parallel"]["ran"] is False


def test_parallel_failure_warns_that_device():
    devs = {"S0": FakeDevice(), "S1": FakeDevice(fail_after=3), "S2": FakeDevice()}
    res, _ = run(devs, parallel=3)
    bad = dev_by(res, "S1")
    assert bad["parallel"]["failures"] > 0
    assert bad["verdict"] == "WARN" and any("parallel" in r for r in bad["reasons"])
    assert dev_by(res, "S0")["verdict"] == "PASS"
    assert res["parallel"]["failures_total"] == bad["parallel"]["failures"]


# ---- limit / serial filter ----------------------------------------------------------------------

def test_limit_probes_only_the_first_n_ready_devices():
    devs = {f"S{i}": FakeDevice() for i in range(5)}
    res, fake = run(devs, limit=2)
    probed = [d["serial"] for d in res["devices"] if d["probed"]]
    assert probed == ["S0", "S1"]
    skipped = dev_by(res, "S3")
    assert skipped["probed"] is False and skipped["verdict"] == "SKIP"
    assert not any(c[1:3] == ["-s", "S3"] for c in fake.calls)
    assert len(res["devices"]) == 5


def test_serial_filter():
    devs = {"S0": FakeDevice(), "S1": FakeDevice(), "S2": FakeDevice()}
    res, _ = run(devs, serials=["S1"])
    assert [d["serial"] for d in res["devices"]] == ["S1"]


def test_unknown_requested_serial_is_reported():
    res, _ = run({"S0": FakeDevice()}, serials=["S0", "NOPE"])
    assert dev_by(res, "NOPE")["state"] == "not_listed"
    assert dev_by(res, "NOPE")["verdict"] == "FAIL"


# ---- outputs ------------------------------------------------------------------------------------

def test_outputs_json_and_text_files(tmp_path):
    fake, clock = make({"SER_OK": FakeDevice(), "SER_UN": FakeDevice(state="unauthorized")})
    code = probe.main(["--out", str(tmp_path), "--shots", "2"], runner=fake, timer=clock,
                      now=lambda: probe.datetime(2026, 12, 3, 8, 30, 15, tzinfo=probe.timezone.utc))
    assert code == 0
    js = tmp_path / "box-probe-20261203T083015Z.json"
    tx = tmp_path / "box-probe-20261203T083015Z.txt"
    assert js.is_file() and tx.is_file()
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["schema"] == "box-probe/1" and data["generated_utc"].startswith("2026-12-03T08:30:15")
    assert [d["serial"] for d in data["devices"]] == ["SER_OK", "SER_UN"]
    assert data["devices"][0]["verdict"] == "PASS" and data["devices"][1]["verdict"] == "FAIL"
    text = tx.read_text(encoding="utf-8")
    assert "SER_OK" in text and "SER_UN" in text and "unauthorized" in text
    assert "สรุป" in text                                  # the Thai summary block
    lines = [l for l in text.strip().splitlines() if l.strip()]
    assert lines[-1].startswith("VERDICT SER_UN: FAIL")
    assert any(l.startswith("VERDICT SER_OK: PASS") for l in lines)
    assert text.index("สรุป") < text.index("VERDICT SER_OK")


def test_default_out_dir_is_runtime_probe():
    ns = probe.parse_args([])
    assert ns.out == "runtime/probe" and ns.shots == 5 and ns.limit is None and ns.parallel is None
    assert ns.serial == [] and ns.adb


def test_outputs_never_contain_the_home_path(tmp_path, monkeypatch):
    home = Path.home()
    adb_exe = str(home / "tools" / "platform-tools" / "adb.exe")
    fake, clock = make({"S": FakeDevice()})
    code = probe.main(["--adb", adb_exe, "--out", str(tmp_path), "--shots", "1"], runner=fake, timer=clock)
    assert code == 0
    for f in tmp_path.iterdir():
        body = f.read_text(encoding="utf-8")
        assert str(home) not in body
        assert str(home).replace("\\", "\\\\") not in body
        assert "platform-tools" in body          # the useful part is kept


def test_main_exit_2_when_adb_missing(tmp_path, capsys):
    fake = FakeAdb(probe, {}, FakeClock(), adb_ok=False)
    code = probe.main(["--out", str(tmp_path)], runner=fake, timer=FakeClock())
    assert code == 2
    assert list(tmp_path.iterdir()) == []
    assert "adb" in capsys.readouterr().out.lower()


def test_main_with_no_devices_writes_report(tmp_path):
    fake, clock = make({})
    assert probe.main(["--out", str(tmp_path)], runner=fake, timer=clock) == 0
    data = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert data["devices"] == []
