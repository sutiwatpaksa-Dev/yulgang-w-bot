"""Wiring of the run log into the runner, the brain, the executor and the notifier."""
import json

import numpy as np
import pytest

from bot import notify, runner
from bot.brain import Brain, StepResult
from bot.config import BotConfig
from bot.states.executor import Executor
from bot.states.types import Capture, Halt, Snapshot, State, Tap
from tests.test_runner import CFG_TEXT, FakeBrain


def write_cfg(tmp_path, extra=""):
    p = tmp_path / "SECRETDIR" / "bot.yaml"
    p.parent.mkdir(exist_ok=True)
    p.write_text(CFG_TEXT + extra, encoding="utf-8")
    return p


def run_main(cfg_file, tmp_path, brain):
    return runner.main(["--config", str(cfg_file), "--log-dir", str(tmp_path / "logs"),
                        "--capture-dir", str(tmp_path / "cap")], build=lambda c, s, k: brain)


def events(tmp_path):
    p = tmp_path / "logs" / "events.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]


def summary(tmp_path):
    return json.loads((tmp_path / "logs" / "run-summary.json").read_text(encoding="utf-8"))


def res(state, actions=(), halt=None):
    return StepResult(Snapshot(state), list(actions), halt, 12.0, 5.0)


# ---- runner -------------------------------------------------------------------------------------

def test_a_halted_run_writes_the_whole_event_story(tmp_path):
    cfg = write_cfg(tmp_path)
    steps = [res(State.FARMING), res(State.DEAD, [Tap(1, 2, "revive")]),
             res(State.CHALLENGE, [Halt("death loop")], halt="death loop")]
    assert run_main(cfg, tmp_path, FakeBrain("death loop", steps)) == 1
    ev = events(tmp_path)
    kinds = [e["kind"] for e in ev]
    assert kinds[0] == "run_start" and kinds[-1] == "run_end"
    assert kinds.count("state") == 3 and kinds.count("halt") == 1
    assert "alert" in kinds and kinds.index("alert") < kinds.index("run_end")
    assert len({e["run"] for e in ev}) == 1
    end = ev[-1]
    assert end["exit_code"] == 1 and end["reason"] == "death loop"
    s = summary(tmp_path)
    assert s["exit_code"] == 1 and s["halt_reason"] == "death loop" and s["state_changes"] == 3
    assert s["last_state"] == "CHALLENGE" and s["run_id"] == ev[0]["run"]


def test_alert_events_mirror_the_notifier_text_without_detail(tmp_path):
    cfg = write_cfg(tmp_path)
    run_main(cfg, tmp_path, FakeBrain("secret reason text", [res(State.FARMING)]))
    alerts = [e for e in events(tmp_path) if e["kind"] == "alert"]
    assert alerts and alerts[0]["alert"] == "halt" and alerts[0]["text"] == "The bot halted state=FARMING"


def test_a_clean_stop_exits_0_with_run_end(tmp_path):
    cfg = write_cfg(tmp_path)
    assert run_main(cfg, tmp_path, FakeBrain(None, [res(State.FARMING)])) == 0
    assert events(tmp_path)[-1]["exit_code"] == 0
    assert summary(tmp_path)["exit_code"] == 0 and summary(tmp_path)["ended_at"]


def test_driver_failure_gets_halt_and_exit_2(tmp_path):
    cfg = write_cfg(tmp_path)
    assert run_main(cfg, tmp_path, FakeBrain("driver failure: adb dead")) == 2
    ev = events(tmp_path)
    h = [e for e in ev if e["kind"] == "halt"]
    assert len(h) == 1 and h[0]["driver_failure"] is True
    assert ev[-1]["exit_code"] == 2


def test_disabled_writes_neither_file_and_changes_nothing_else(tmp_path):
    cfg = write_cfg(tmp_path, "runlog_enabled: false\n")
    assert run_main(cfg, tmp_path, FakeBrain("death loop", [res(State.FARMING)])) == 1
    logs = tmp_path / "logs"
    assert not (logs / "events.jsonl").exists() and not (logs / "run-summary.json").exists()
    assert (logs / "bot.log").exists() and (logs / "status.json").exists()


def test_events_carry_no_config_paths_or_secrets(tmp_path):
    cfg = write_cfg(tmp_path)
    run_main(cfg, tmp_path, FakeBrain("death loop", [res(State.FARMING)]))
    text = (tmp_path / "logs" / "events.jsonl").read_text(encoding="utf-8")
    text += (tmp_path / "logs" / "run-summary.json").read_text(encoding="utf-8")
    for needle in ("SECRETDIR", "SECRETPLACE", "bot.yaml", str(tmp_path)):
        assert needle not in text


def test_a_broken_run_log_never_changes_the_exit_code(tmp_path):
    cfg = write_cfg(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "events.jsonl").mkdir()          # cannot be opened as a file
    (tmp_path / "logs" / "run-summary.json").mkdir()      # cannot be replaced
    assert run_main(cfg, tmp_path, FakeBrain("death loop", [res(State.FARMING)])) == 1


def test_an_unexpected_crash_still_ends_the_run_in_the_log_and_propagates(tmp_path):
    cfg = write_cfg(tmp_path)
    with pytest.raises(RuntimeError):
        run_main(cfg, tmp_path, FakeBrain(exc=RuntimeError("boom with SECRETDIR")))
    end = events(tmp_path)[-1]
    assert end["kind"] == "run_end" and end["exit_code"] == -1
    assert end["reason"] == "crash: RuntimeError"
    assert summary(tmp_path)["exit_code"] == -1


class FakeDriver:
    def __init__(self):
        self.stats = {"calls": 0}
        self.on_event = None


class FakeExecutor:
    on_capture = None


class BrainWithParts(FakeBrain):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.driver, self.executor = FakeDriver(), FakeExecutor()

    def run(self, should_stop=None, on_step=None):
        self.driver.on_event("adb_retry", step="plain", cmd="shell input", error="device offline")
        self.executor.on_capture("unknown_screen", "20261203_000000_unknown_screen.png")
        self.driver.stats["calls"] = 5
        return super().run(should_stop, on_step)


def test_the_driver_and_executor_hooks_are_connected(tmp_path):
    cfg = write_cfg(tmp_path)
    run_main(cfg, tmp_path, BrainWithParts(None, [res(State.FARMING)]))
    kinds = [e["kind"] for e in events(tmp_path)]
    assert "adb_retry" in kinds and "capture" in kinds
    s = summary(tmp_path)
    assert s["captures"] == 1 and s["driver_stats"] == {"calls": 5}
    assert s["driver_events"] == {"adb_retry": 1}


# ---- brain ----------------------------------------------------------------------------------------

class Detector:
    def detect(self, frame, app):
        return Snapshot(State.FARMING)


class Policy:
    def decide(self, snap):
        return []


class Exec:
    def execute(self, actions, frame):
        return None


class Drv:
    def screencap(self):
        return np.zeros((2, 2, 3), np.uint8)

    def current_app(self):
        return "x"


def test_step_reports_its_own_timing_and_exposes_driver_and_executor():
    ticks = iter([0.0, 0.040, 0.100])         # start, after screencap, end
    d, e = Drv(), Exec()
    brain = Brain(BotConfig(ldplayer_path="x", mode="level"), d, Detector(), Policy(), e,
                  timer=lambda: next(ticks))
    r = brain.step()
    assert r.screencap_ms == 40.0 and r.step_ms == 100.0
    assert brain.driver is d and brain.executor is e


def test_step_result_equality_ignores_timing():
    a = StepResult(Snapshot(State.FARMING), [], None, 1.0, 2.0)
    b = StepResult(Snapshot(State.FARMING), [], None)
    assert a == b


# ---- executor ----------------------------------------------------------------------------------------

class CapDriver:
    pass


def test_executor_reports_captures_by_file_name_only(tmp_path):
    ex = Executor(CapDriver(), sleep=lambda s: None, capture_dir=tmp_path / "cap",
                  clock=lambda: 1700000000.0)
    got = []
    ex.on_capture = lambda reason, name: got.append((reason, name))
    ex.execute([Capture("unknown screen!")], np.zeros((9, 16, 3), np.uint8))
    assert len(got) == 1 and got[0][0] == "unknown screen!"
    assert got[0][1].endswith("unknown_screen.png") and "/" not in got[0][1]


def test_executor_survives_a_raising_capture_observer(tmp_path):
    ex = Executor(CapDriver(), sleep=lambda s: None, capture_dir=tmp_path / "cap")
    ex.on_capture = lambda r, n: 1 / 0
    ex.execute([Capture("x")], np.zeros((9, 16, 3), np.uint8))
    assert len(list((tmp_path / "cap").iterdir())) == 1


# ---- notifier ------------------------------------------------------------------------------------------

class Chan:
    name, threaded = "c", False

    def send(self, event):
        pass


def test_notifier_mirrors_sent_alerts_only_and_survives_a_raising_mirror():
    cfg = BotConfig(ldplayer_path="x", mode="level", notify_cooldown_s=900.0)
    seen = []
    n = notify.Notifier([Chan()], cfg, lambda: 0.0, on_alert=seen.append)
    n.emit(notify.Event("stalled", n=700, state="FARMING"))
    n.emit(notify.Event("stalled", n=800, state="FARMING"))       # cooldown: suppressed
    assert [e.kind for e in seen] == ["stalled"]
    bad = notify.Notifier([Chan()], cfg, lambda: 0.0, on_alert=lambda e: 1 / 0)
    bad.emit(notify.Event("halt"))
    assert bad.summary()["counts"] == {"halt": 1}


# ---- recorder -> analyze (the schema the two halves share) ---------------------------------------------

def test_a_recorded_run_is_understood_by_analyze(tmp_path, capsys):
    from bot import diag
    from bot.runlog import RunLog
    from bot.runrecorder import RunRecorder

    t = [1000.0]
    clock = lambda: t[0]
    wall = lambda: 1796205296.0 + t[0] - 1000.0
    cfg = BotConfig(ldplayer_path="x", mode="level", heartbeat_interval_s=30.0)
    rl = RunLog(tmp_path / "events.jsonl", "RUNZ", clock, wall)
    rec = RunRecorder(rl, cfg, clock, wall, "RUNZ", tmp_path / "run-summary.json",
                      free_ram=lambda: 3000)
    rec.start(info={"commit": "abc", "python": "3.12", "opencv": "4.9"})
    for state, dt in ((State.FARMING, 40), (State.DEAD, 5), (State.FARMING, 70)):
        rec.step(res(state))
        t[0] += dt
    rec.driver_event("adb_retry", step="plain", cmd="shell input", error="device offline")
    rec.capture("unknown_screen", "a.png")
    rec.finish(1, "death loop")
    rec.close()
    code = diag.main(["analyze", "--log-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Run: RUNZ" in out and "FARMING -> DEAD" in out and "adb_retry: 1" in out
    assert "Exit code: 1 (halt)" in out and "death loop" in out and "Captures: 1" in out
    assert "Heartbeats: 1" in out


def test_close_without_finish_still_ends_the_run_in_the_log(tmp_path):
    from bot.runlog import RunLog
    from bot.runrecorder import RunRecorder

    clock = lambda: 5.0
    rl = RunLog(tmp_path / "events.jsonl", "R", clock, lambda: 0.0)
    rec = RunRecorder(rl, BotConfig(ldplayer_path="x", mode="level"), clock, lambda: 0.0, "R",
                      tmp_path / "run-summary.json")
    rec.start(info={})
    rec.close()
    last = json.loads((tmp_path / "events.jsonl").read_text().splitlines()[-1])
    assert last["kind"] == "run_end" and last["exit_code"] == -2
