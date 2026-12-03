"""AdbDriver.on_event hook and the per-call timing counters in drv.stats (docs/logging.md)."""
import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.driver.adb import AdbDriver, CommandTimeout, DriverError, RunResult

PNG = cv2.imencode(".png", np.zeros((900, 1600, 3), np.uint8))[1].tobytes()
JUNK = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 200


class Runner:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r


class Timer:
    """Each reading advances by `step` seconds."""

    def __init__(self, step=0.010):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


def make(*results, physical=False, timer=None):
    kw = {"adb_serial": "SER1"} if physical else {}
    cfg = BotConfig(ldplayer_path=r"D:\LD", adb_path=r"C:\Users\someone\ADB.exe", mode="level", **kw)
    drv = AdbDriver(cfg, runner=Runner(*results), sleep=lambda s: None,
                    timer=timer or Timer())
    events = []
    drv.on_event = lambda kind, **f: events.append((kind, f))
    return drv, events


def kinds(events):
    return [k for k, _ in events]


def test_on_event_defaults_to_none():
    cfg = BotConfig(ldplayer_path="x", adb_path="a", mode="level")
    assert AdbDriver(cfg, runner=Runner(RunResult(0, b"", b""))).on_event is None


def test_existing_stats_keys_are_kept():
    drv, _ = make(RunResult(0, PNG, b""))
    assert drv.stats["screencap_salvaged"] == 0 and drv.stats["screencap_retries"] == 0


def test_timing_counters_count_calls_total_and_max_in_ms():
    drv, _ = make(RunResult(0, PNG, b""))
    drv.tap(1, 1)
    drv.tap(2, 2)
    drv.screencap()
    s = drv.stats
    assert s["calls"] == 3
    assert s["screencap_calls"] == 1
    assert s["total_ms"] == pytest.approx(30.0, abs=0.5)
    assert s["max_ms"] == pytest.approx(10.0, abs=0.5)
    assert s["screencap_total_ms"] == pytest.approx(10.0, abs=0.5)
    assert s["screencap_max_ms"] == pytest.approx(10.0, abs=0.5)


def test_timing_is_counted_even_when_the_call_fails():
    drv, _ = make(RunResult(1, b"", b"error: nope"))
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    assert drv.stats["calls"] == 1 and drv.stats["max_ms"] > 0


def test_a_connectivity_failure_emits_adb_retry_per_ladder_step_then_adb_failure():
    drv, events = make(RunResult(1, b"", b"error: device offline"), physical=True)
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    retries = [f for k, f in events if k == "adb_retry"]
    assert [f["step"] for f in retries] == ["plain", "retry", "restart_server"]
    assert all("offline" in f["error"] for f in retries)
    assert kinds(events)[-1] == "adb_failure"
    assert events[-1][1]["cmd"] == "shell input"


def test_a_timeout_event_does_not_carry_the_command_line_or_paths():
    drv, events = make(CommandTimeout(r"timeout after 15s: ['C:\Users\someone\ADB.exe', '-s', 'X']"),
                       physical=True)
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    text = repr(events)
    assert "someone" not in text and "ADB.exe" not in text
    assert any("timeout" in f.get("error", "") for k, f in events if k == "adb_retry")


def test_event_error_text_is_short_and_printable():
    drv, events = make(RunResult(1, JUNK, b"closed " + b"x" * 5000), physical=True)
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    for _, f in events:
        err = f.get("error", "")
        assert len(err) <= 300 and err.isprintable()


def test_screencap_salvaged_emits_an_event():
    drv, events = make(RunResult(1, PNG, b""))
    drv.screencap()
    assert kinds(events) == ["screencap_salvaged"]


def test_screencap_retry_emits_an_event_with_the_reason():
    drv, events = make(RunResult(1, JUNK, b""), RunResult(0, PNG, b""))
    drv.screencap()
    assert "screencap_retry" in kinds(events)
    f = dict(events)["screencap_retry"]
    assert f["attempt"] == 1 and isinstance(f["reason"], str)


def test_screencap_with_an_invalid_image_emits_a_retry():
    drv, events = make(RunResult(0, b"not a png", b""), RunResult(0, PNG, b""))
    drv.screencap()
    assert dict(events)["screencap_retry"]["reason"] == "invalid image"


def test_an_ordinary_command_error_emits_adb_failure_without_retries():
    drv, events = make(RunResult(1, b"", b"error: bad activity"))
    with pytest.raises(DriverError):
        drv.start_app()
    assert kinds(events) == ["adb_failure"]
    assert "bad activity" in events[0][1]["error"]


def test_a_raising_hook_never_breaks_the_driver():
    drv, _ = make(RunResult(1, PNG, b""))

    def boom(kind, **f):
        raise RuntimeError("hook bug")

    drv.on_event = boom
    assert drv.screencap().shape[:2] == (900, 1600)     # salvaged, hook raised, still fine
    assert drv.stats["screencap_salvaged"] == 1


def test_no_hook_means_no_events_and_no_errors():
    drv, _ = make(RunResult(1, PNG, b""))
    drv.on_event = None
    drv.screencap()


def test_the_final_failure_event_has_no_command_line_either():
    drv, events = make(CommandTimeout(r"timeout after 15s: ['C:\Users\someone\ADB.exe']"))
    drv.reboot_emulator = lambda: None          # let the ladder run to its end
    with pytest.raises(DriverError) as e:
        drv.tap(1, 1)
    assert "someone" in str(e.value)             # the exception itself is unchanged
    fail = dict(events)["adb_failure"]
    assert "someone" not in repr(events) and fail["error"].startswith("unreachable after full")
