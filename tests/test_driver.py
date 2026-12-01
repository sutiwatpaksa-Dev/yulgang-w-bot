import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.driver.adb import AdbDriver, CommandTimeout, DriverError, RunResult

SERIAL = "127.0.0.1:5555"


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
        result = self.handler(argv)
        if isinstance(result, Exception):
            raise result
        return result


def kind(argv):
    if argv[0].endswith("ldconsole.exe"):
        return "reboot"
    if "kill-server" in argv:
        return "kill"
    if "connect" in argv:
        return "connect"
    if "echo" in argv:
        return "echo"
    if "tap" in argv:
        return "tap"
    return "other"


def make(handler, **cfg_kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", adb_path="ADB", mode="level", **cfg_kw)
    runner = FakeRunner(handler)
    sleeps = []
    drv = AdbDriver(cfg, runner=runner, sleep=sleeps.append)
    return drv, runner, sleeps


def png_bytes(h=900, w=1600):
    return cv2.imencode(".png", np.zeros((h, w, 3), np.uint8))[1].tobytes()


# ---- basic commands -------------------------------------------------------

def test_tap_command_always_targets_serial():
    drv, runner, _ = make(lambda a: ok())
    drv.tap(10, 20)
    assert runner.calls == [["ADB", "-s", SERIAL, "shell", "input", "tap", "10", "20"]]


def test_swipe_command():
    drv, runner, _ = make(lambda a: ok())
    drv.swipe(1, 2, 3, 4, 300)
    assert runner.calls == [["ADB", "-s", SERIAL, "shell", "input", "swipe",
                             "1", "2", "3", "4", "300"]]


def test_screencap_decodes_png_to_bgr_array():
    drv, runner, _ = make(lambda a: ok(png_bytes()))
    frame = drv.screencap()
    assert frame.shape == (900, 1600, 3)
    assert runner.calls[0][-3:] == ["exec-out", "screencap", "-p"]


def test_screencap_garbage_retries_once_then_raises_without_escalating():
    drv, runner, _ = make(lambda a: ok(b"not a png"))
    with pytest.raises(DriverError, match="screencap"):
        drv.screencap()
    assert [kind(c) for c in runner.calls] == ["other", "other"]


def test_start_and_stop_app():
    drv, runner, _ = make(lambda a: ok())
    drv.start_app()
    drv.stop_app()
    assert runner.calls[0][3:] == ["shell", "am", "start", "-n",
                                   "com.efun.aerxjhw.sea.ld/com.efun.lqs.android.MainActivity"]
    assert runner.calls[1][3:] == ["shell", "am", "force-stop", "com.efun.aerxjhw.sea.ld"]


def test_current_app_parses_package_or_none():
    focus = b"  mCurrentFocus=Window{d40137c u0 com.ldmnq.launcher3/com.android.launcher3.Launcher}\n"
    drv, _, _ = make(lambda a: ok(focus))
    assert drv.current_app() == "com.ldmnq.launcher3"
    drv2, _, _ = make(lambda a: ok(b"  mCurrentFocus=null\n"))
    assert drv2.current_app() is None
    drv3, _, _ = make(lambda a: ok(b"nothing useful"))
    assert drv3.current_app() is None


def test_screen_size_prefers_override():
    drv, _, _ = make(lambda a: ok(b"Physical size: 1600x900\n"))
    assert drv.screen_size() == (1600, 900)
    drv2, _, _ = make(lambda a: ok(b"Physical size: 1600x900\nOverride size: 1280x720\n"))
    assert drv2.screen_size() == (1280, 720)


# ---- recovery ladder --------------------------------------------------------

def test_single_timeout_is_just_retried():
    state = {"n": 0}

    def handler(a):
        state["n"] += 1
        return CommandTimeout("t") if state["n"] == 1 else ok()

    drv, runner, _ = make(handler)
    drv.tap(1, 1)
    assert [kind(c) for c in runner.calls] == ["tap", "tap"]


def test_offline_stderr_triggers_recovery():
    state = {"n": 0}

    def handler(a):
        if kind(a) == "tap":
            state["n"] += 1
            return offline() if state["n"] <= 2 else ok()
        return ok()

    drv, runner, _ = make(handler)
    drv.tap(1, 1)
    kinds = [kind(c) for c in runner.calls]
    assert kinds == ["tap", "tap", "kill", "connect", "tap"]


def test_recovers_after_server_restart_without_rebooting_emulator():
    state = {"n": 0}

    def handler(a):
        if kind(a) == "tap":
            state["n"] += 1
            return CommandTimeout("t") if state["n"] <= 2 else ok()
        return ok()

    drv, runner, _ = make(handler)
    drv.tap(1, 1)
    assert [kind(c) for c in runner.calls] == ["tap", "tap", "kill", "connect", "tap"]


def test_full_escalation_order_then_driver_error():
    def handler(a):
        if kind(a) == "tap":
            return CommandTimeout("t")
        if kind(a) == "echo":
            return ok(b"ok\n")
        return ok()

    drv, runner, _ = make(handler)
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    assert [kind(c) for c in runner.calls] == [
        "tap", "tap",            # plain + retry
        "kill", "connect", "tap",  # restart adb server
        "reboot", "connect", "echo", "tap",  # reboot emulator, wait boot, last try
    ]
    reboot = runner.calls[5]
    assert reboot == [r"D:\LD\ldconsole.exe", "reboot", "--index", "0"]


def test_non_connectivity_failure_raises_immediately_without_recovery():
    drv, runner, _ = make(lambda a: RunResult(1, b"", b"Error: Activity class does not exist"))
    with pytest.raises(DriverError, match="Activity class"):
        drv.start_app()
    assert len(runner.calls) == 1


# ---- reboot ------------------------------------------------------------------

def test_reboot_waits_until_adb_answers():
    state = {"n": 0}

    def handler(a):
        if kind(a) == "echo":
            state["n"] += 1
            return offline() if state["n"] <= 2 else ok(b"ok\n")
        return ok()

    drv, runner, sleeps = make(handler)
    drv.reboot_emulator()
    assert len(sleeps) == 3  # 1 settle wait (old instance shutting down) + 2 failed polls
    assert kind(runner.calls[0]) == "reboot"


def test_reboot_gives_up_after_boot_timeout():
    def handler(a):
        return offline() if kind(a) == "echo" else ok()

    drv, _, sleeps = make(handler, boot_timeout_s=30.0)
    with pytest.raises(DriverError, match="boot"):
        drv.reboot_emulator()
    assert 1 <= len(sleeps) <= 31


def test_driver_never_uses_svc_network_commands():
    drv, runner, _ = make(lambda a: ok(png_bytes()))
    drv.tap(1, 1)
    drv.screencap()
    drv.start_app()
    assert not any("svc" in part for call in runner.calls for part in call)


def test_key_event_sends_android_keycode_to_serial():
    drv, runner, _ = make(lambda a: ok())
    drv.key_event(4)
    assert runner.calls == [["ADB", "-s", SERIAL, "shell", "input", "keyevent", "4"]]


def test_reboot_uses_a_posix_ldconsole_path_under_wsl():
    cfg = BotConfig(ldplayer_path="/mnt/d/LDPlayer/LDPlayer9", adb_path="ADB", mode="level")
    runner = FakeRunner(lambda a: ok(b"ok\n"))
    AdbDriver(cfg, runner=runner, sleep=lambda s: None).reboot_emulator()
    assert runner.calls[0] == ["/mnt/d/LDPlayer/LDPlayer9/ldconsole.exe", "reboot", "--index", "0"]
