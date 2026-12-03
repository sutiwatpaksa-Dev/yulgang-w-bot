"""Driver error handling found in the real run of 2026-12-02 16:59 (IN_DUNGEON, RAM tight):
`adb exec-out screencap -p` exited 1 with a complete PNG on stdout and an empty stderr. The driver
put the whole binary into the error text (1.9 MB log) and, because the text matched no connectivity
pattern, raised at once instead of retrying: the bot died (exit 2) on one transient glitch."""
import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.driver.adb import AdbDriver, DriverError, RunResult

PNG = cv2.imencode(".png", np.zeros((900, 1600, 3), np.uint8))[1].tobytes()
JUNK = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 200   # looks like a PNG, is not decodable


class Runner:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def make(*results):
    cfg = BotConfig(ldplayer_path=r"D:\LD", adb_path="ADB", mode="level")
    runner = Runner(*results)
    return AdbDriver(cfg, runner=runner, sleep=lambda s: None), runner


def printable(text: str) -> bool:
    return all(c.isprintable() or c in "\n\t" for c in text)


def test_a_failed_command_never_puts_binary_output_in_the_error():
    drv, _ = make(RunResult(1, JUNK, b""))
    with pytest.raises(DriverError) as e:
        drv.tap(1, 1)
    msg = str(e.value)
    assert len(msg) < 400 and printable(msg)
    assert f"{len(JUNK)} bytes" in msg           # says how much output there was, not what


def test_stderr_text_is_kept_but_cut_and_cleaned():
    drv, _ = make(RunResult(1, b"", b"error: something\x00odd " + b"x" * 2000))
    with pytest.raises(DriverError) as e:
        drv.tap(1, 1)
    msg = str(e.value)
    assert "error: something" in msg and len(msg) < 400 and printable(msg)


def test_screencap_with_a_nonzero_exit_but_a_complete_png_is_accepted_and_counted():
    drv, runner = make(RunResult(1, PNG, b""))
    img = drv.screencap()
    assert img.shape[:2] == (900, 1600)
    assert len(runner.calls) == 1
    assert drv.stats["screencap_salvaged"] == 1


def test_screencap_retries_once_after_a_failed_command_then_succeeds():
    drv, runner = make(RunResult(1, JUNK, b""), RunResult(0, PNG, b""))
    assert drv.screencap().shape[:2] == (900, 1600)
    assert len(runner.calls) == 2
    assert drv.stats["screencap_retries"] == 1


def test_screencap_that_keeps_failing_raises_a_short_error_after_one_retry():
    drv, runner = make(RunResult(1, JUNK, b""))
    with pytest.raises(DriverError) as e:
        drv.screencap()
    assert len(runner.calls) == 2 and len(str(e.value)) < 600 and printable(str(e.value))


def test_connectivity_errors_still_climb_the_recovery_ladder():
    # unchanged behaviour: "device offline" is a connectivity failure, not a one-off glitch
    drv, runner = make(RunResult(1, b"", b"error: device offline"))
    with pytest.raises(DriverError):
        drv.tap(1, 1)
    assert any("kill-server" in c for c in runner.calls)
