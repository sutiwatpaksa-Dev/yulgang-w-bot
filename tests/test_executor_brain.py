import cv2
import numpy as np

from bot.brain import Brain
from bot.config import BotConfig
from bot.states.executor import Executor
from bot.states.types import (Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Tap,
                              Wait)


class FakeDriver:
    def __init__(self, frame=None, app="com.efun.aerxjhw.sea.ld"):
        self.frame = frame if frame is not None else np.zeros((900, 1600, 3), np.uint8)
        self.app = app
        self.calls = []

    def screencap(self):
        return self.frame

    def current_app(self):
        return self.app

    def tap(self, x, y):
        self.calls.append(("tap", x, y))

    def key_event(self, code):
        self.calls.append(("key", code))

    def start_app(self):
        self.calls.append(("start",))

    def stop_app(self):
        self.calls.append(("stop",))


def make_executor(tmp_path, driver=None):
    sleeps = []
    d = driver or FakeDriver()
    ex = Executor(d, sleep=sleeps.append, capture_dir=tmp_path / "captures",
                  clock=lambda: 1700000000.0)
    return ex, d, sleeps


def test_executor_runs_actions_in_order(tmp_path):
    ex, d, sleeps = make_executor(tmp_path)
    halt = ex.execute([Tap(5, 6), Wait(2.5), Back(), StopApp(), StartApp()], frame=d.frame)
    assert halt is None
    assert d.calls == [("tap", 5, 6), ("key", 4), ("stop",), ("start",)]
    assert sleeps == [2.5]


def test_executor_stops_at_halt_and_returns_reason(tmp_path):
    ex, d, _ = make_executor(tmp_path)
    halt = ex.execute([Tap(1, 1), Halt("death loop"), Tap(2, 2)], frame=d.frame)
    assert halt == "death loop"
    assert d.calls == [("tap", 1, 1)]  # nothing after the Halt runs


def test_capture_writes_a_png_to_the_capture_dir(tmp_path):
    ex, d, _ = make_executor(tmp_path)
    frame = np.full((900, 1600, 3), 77, np.uint8)
    ex.execute([Capture("unknown screen!")], frame=frame)
    files = list((tmp_path / "captures").glob("*.png"))
    assert len(files) == 1
    assert "unknown_screen" in files[0].name  # reason is made filename-safe
    img = cv2.imdecode(np.fromfile(str(files[0]), np.uint8), cv2.IMREAD_COLOR)
    assert img.shape == (900, 1600, 3) and int(img[0, 0, 0]) == 77


# ---- brain: wiring screencap -> detect -> decide -> execute ---------------------------

class FakeDetector:
    def __init__(self, states):
        self.states = list(states)

    def detect(self, frame, app):
        return Snapshot(self.states.pop(0), app=app)


def make_brain(tmp_path, states, **cfg_kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level", poll_interval_s=1.5, **cfg_kw)
    d = FakeDriver()
    sleeps = []
    ex = Executor(d, sleep=sleeps.append, capture_dir=tmp_path / "c", clock=lambda: 0.0)
    from bot.states.policy import Policy
    brain = Brain(cfg, d, FakeDetector(states), Policy(cfg, lambda: 0.0), ex, sleep=sleeps.append)
    return brain, d, sleeps


def test_step_dismisses_a_popup_end_to_end(tmp_path):
    brain, d, _ = make_brain(tmp_path, [State.POPUP_QUICKUSE])
    result = brain.step()
    assert result.snapshot.state is State.POPUP_QUICKUSE
    assert ("tap", 1355, 424) in d.calls
    assert result.halt is None


def test_run_loops_until_halt_and_sleeps_the_poll_interval(tmp_path):
    brain, d, sleeps = make_brain(tmp_path, [State.FARMING, State.FARMING, State.CHALLENGE])
    reason = brain.run()
    assert "challenge" in reason.lower()
    assert sleeps.count(1.5) == 2  # polled twice before the halting frame


def test_run_stops_when_asked(tmp_path):
    brain, _, _ = make_brain(tmp_path, [State.FARMING] * 10)
    steps = []
    assert brain.run(should_stop=lambda: len(steps.append(1) or steps) > 3) is None


def test_run_halts_with_a_reason_when_the_driver_gives_up(tmp_path):
    from bot.driver.adb import DriverError
    brain, d, _ = make_brain(tmp_path, [State.FARMING])

    def boom():
        raise DriverError("adb unreachable after full recovery")

    d.screencap = boom
    reason = brain.run()
    assert "driver" in reason.lower() and "unreachable" in reason
