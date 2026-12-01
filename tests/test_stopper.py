import threading
import time

import numpy as np

from bot.brain import Brain
from bot.config import BotConfig
from bot.states.executor import Executor
from bot.states.policy import Policy
from bot.states.types import Snapshot, StartApp, State, StopApp, Wait
from bot.stopper import Stopper


def test_wait_returns_early_when_another_thread_sets_it():
    s = Stopper()
    threading.Timer(0.2, s._event.set).start()
    t0 = time.monotonic()
    assert s.wait(900) is True
    assert time.monotonic() - t0 < 1.5
    assert s.stopped


def test_wait_runs_full_short_duration_when_not_stopped():
    s = Stopper()
    t0 = time.monotonic()
    assert s.wait(0.1) is False
    assert time.monotonic() - t0 >= 0.09
    assert not s.stopped


def test_stop_file_makes_stopped_true_and_ends_wait(tmp_path):
    f = tmp_path / "STOP"
    s = Stopper(stop_file=f)
    assert not s.stopped
    threading.Timer(0.2, f.write_text, args=("x",)).start()
    t0 = time.monotonic()
    assert s.wait(900) is True
    assert time.monotonic() - t0 < 2.0
    assert s.stopped


class _Driver:
    def __init__(self):
        self.calls = []
        self.frame = np.zeros((9, 16, 3), np.uint8)

    def screencap(self):
        return self.frame

    def current_app(self):
        return "pkg"

    def start_app(self):
        self.calls.append("start")

    def stop_app(self):
        self.calls.append("stop")


def test_executor_skips_remaining_actions_after_stop_during_wait(tmp_path):
    d = _Driver()
    stop = {"v": False}

    def sleep(sec):
        stop["v"] = True  # the stop request arrives during the long back-off Wait

    ex = Executor(d, sleep=sleep, capture_dir=tmp_path, should_stop=lambda: stop["v"])
    assert ex.execute([StopApp(), Wait(900), StartApp()], frame=d.frame) is None
    assert d.calls == ["stop"]  # StartApp never ran


class _Det:
    def detect(self, frame, app):
        return Snapshot(State.FARMING, app=app)


def test_brain_run_returns_none_on_stop(tmp_path):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level")
    s = Stopper()
    d = _Driver()
    ex = Executor(d, sleep=s.wait, capture_dir=tmp_path, should_stop=lambda: s.stopped)
    brain = Brain(cfg, d, _Det(), Policy(cfg, lambda: 0.0), ex, sleep=s.wait)
    threading.Timer(0.3, s._event.set).start()
    t0 = time.monotonic()
    assert brain.run(should_stop=lambda: s.stopped) is None
    assert time.monotonic() - t0 < 3.0


def test_brain_run_calls_on_step_for_each_step(tmp_path):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level")
    d = _Driver()
    ex = Executor(d, sleep=lambda s: None, capture_dir=tmp_path)
    brain = Brain(cfg, d, _Det(), Policy(cfg, lambda: 0.0), ex, sleep=lambda s: None)
    seen = []
    n = {"i": 0}

    def stop():
        n["i"] += 1
        return n["i"] > 3

    assert brain.run(should_stop=stop, on_step=seen.append) is None
    assert len(seen) == 3 and seen[0].snapshot.state is State.FARMING
