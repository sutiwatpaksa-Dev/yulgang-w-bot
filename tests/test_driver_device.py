"""Physical devices (box phones) through the same adb driver (docs/box-phone-option.md).

- `adb_serial` names the device; USB serials never get `adb connect`; a physical device is never
  rebooted through ldconsole; taps/swipes follow the real frame size (reference is 1600x900).
"""
import cv2
import numpy as np
import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.driver.adb import AdbDriver, DriverError, RunResult

USB = "R58M12ABCDE"
NET = "192.168.1.50:5555"


def ok(stdout=b""):
    return RunResult(0, stdout, b"")


def offline():
    return RunResult(1, b"", b"error: device offline")


class FakeRunner:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        return self.handler(argv)


def png(w, h):
    return cv2.imencode(".png", np.zeros((h, w, 3), np.uint8))[1].tobytes()


def make(handler, serial=USB):
    cfg = BotConfig(ldplayer_path="", adb_path="ADB", adb_serial=serial, mode="level")
    runner = FakeRunner(handler)
    return AdbDriver(cfg, runner=runner, sleep=lambda s: None), runner


# ---- config ---------------------------------------------------------------------------------

def test_serial_is_the_adb_serial_when_given_else_the_local_port():
    assert BotConfig(ldplayer_path="x", adb_serial=USB).serial == USB
    assert BotConfig(ldplayer_path="x", adb_port=5559).serial == "127.0.0.1:5559"


def write(tmp_path, text):
    p = tmp_path / "c.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_a_device_config_needs_no_ldplayer_path_but_does_need_adb_path(tmp_path):
    cfg = load_config(write(tmp_path, f"adb_serial: '{USB}'\nadb_path: 'adb'\nmode: level\n"))
    assert cfg.serial == USB and cfg.adb_path == "adb"
    with pytest.raises(ConfigError, match="ldplayer_path"):
        load_config(write(tmp_path, f"adb_serial: '{USB}'\nmode: level\n"))


@pytest.mark.parametrize("bad", ["", "has space", "a\tb"])
def test_a_bad_adb_serial_is_rejected(tmp_path, bad):
    with pytest.raises(ConfigError, match="adb_serial"):
        load_config(write(tmp_path, f"ldplayer_path: 'x'\nadb_serial: '{bad}'\nmode: level\n"))


# ---- recovery ladder ------------------------------------------------------------------------

def test_usb_device_is_never_adb_connected_nor_rebooted_through_ldconsole():
    drv, runner = make(lambda a: offline())
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    flat = [" ".join(c) for c in runner.calls]
    assert any("kill-server" in c for c in flat)           # the adb server restart still happens
    assert not any(" connect" in c for c in flat)          # but no `adb connect <usb serial>`
    assert not any("ldconsole" in c for c in flat)         # and no emulator reboot


def test_a_network_device_is_reconnected_but_still_never_rebooted_through_ldconsole():
    drv, runner = make(lambda a: offline(), serial=NET)
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    flat = [" ".join(c) for c in runner.calls]
    assert any(c == f"ADB connect {NET}" for c in flat)
    assert not any("ldconsole" in c for c in flat)


def test_every_command_targets_the_device_serial():
    drv, runner = make(lambda a: ok())
    drv.key_event(4)
    assert runner.calls == [["ADB", "-s", USB, "shell", "input", "keyevent", "4"]]


# ---- coordinates: reference 1600x900 -> the real frame size -----------------------------------

def test_taps_and_swipes_are_scaled_to_the_last_frame_size():
    def handler(argv):
        return ok(png(1280, 720)) if "screencap" in argv else ok()
    drv, runner = make(handler)
    drv.screencap()
    drv.tap(800, 450)
    drv.swipe(1600, 900, 0, 0, 300)
    assert runner.calls[-2][-3:] == ["tap", "640", "360"]
    assert runner.calls[-1][-6:] == ["swipe", "1280", "720", "0", "0", "300"]


def test_no_scaling_on_a_reference_sized_frame_or_before_any_frame():
    def handler(argv):
        return ok(png(1600, 900)) if "screencap" in argv else ok()
    drv, runner = make(handler)
    drv.tap(10, 20)                       # no frame seen yet
    drv.screencap()
    drv.tap(10, 20)                       # reference-sized frame
    assert runner.calls[0][-3:] == ["tap", "10", "20"]
    assert runner.calls[-1][-3:] == ["tap", "10", "20"]


def test_scaling_follows_a_changed_frame_size():
    sizes = iter([(1920, 1080), (1600, 900)])
    def handler(argv):
        return ok(png(*next(sizes))) if "screencap" in argv else ok()
    drv, runner = make(handler)
    drv.screencap()
    drv.tap(1600, 900)
    drv.screencap()
    drv.tap(1600, 900)
    taps = [c[-2:] for c in runner.calls if "tap" in c]
    assert taps == [["1920", "1080"], ["1600", "900"]]
