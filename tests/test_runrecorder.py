"""bot.runrecorder: turns what the runner sees into events.jsonl + run-summary.json."""
import json
from pathlib import Path

from bot.brain import StepResult
from bot.config import BotConfig
from bot.runlog import RunLog
from bot.runrecorder import RunRecorder, describe_action, read_free_ram_mb
from bot.states.types import Back, Capture, Halt, Snapshot, State, StopApp, Tap, Wait


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def res(state, actions=(), halt=None, step_ms=0.0, screencap_ms=0.0):
    return StepResult(Snapshot(state), list(actions), halt, step_ms, screencap_ms)


class Rig:
    def __init__(self, tmp_path, interval=60.0, ram=None, driver_stats=None, **cfgkw):
        self.dir = tmp_path
        self.clock = Clock()
        self.wall = lambda: 1796205296.0 + (self.clock.t - 1000.0)
        self.cfg = BotConfig(ldplayer_path="x", mode="level", heartbeat_interval_s=interval, **cfgkw)
        self.runlog = RunLog(tmp_path / "events.jsonl", "RUNX", self.clock, self.wall)
        self.dstats = driver_stats if driver_stats is not None else {}
        self.counters = {"deaths": 0, "seconds": {}}
        self.rec = RunRecorder(self.runlog, self.cfg, self.clock, self.wall, "RUNX",
                               tmp_path / "run-summary.json", counters=lambda: self.counters,
                               driver_stats=lambda: self.dstats,
                               free_ram=lambda: ram)

    def events(self, kind=None):
        p = self.dir / "events.jsonl"
        if not p.exists():
            return []
        out = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        return [e for e in out if kind is None or e["kind"] == kind]

    def summary(self):
        return json.loads((self.dir / "run-summary.json").read_text(encoding="utf-8"))


INFO = {"commit": "abc1234", "python": "3.12.0", "opencv": "4.9.0"}


def test_describe_action_is_short_and_has_no_screen_data():
    assert describe_action(Tap(1208, 328, "bot_go_now")) == "Tap(1208,328) bot_go_now"
    assert describe_action(Tap(1, 2)) == "Tap(1,2)"
    assert describe_action(Wait(2.5)) == "Wait(2.5)"
    assert describe_action(Back()) == "Back" and describe_action(StopApp()) == "StopApp"
    assert describe_action(Capture("unknown_screen")) == "Capture unknown_screen"
    assert describe_action(Halt("x" * 1000)).startswith("Halt x") and len(describe_action(Halt("x" * 1000))) <= 120
    assert describe_action(object()) == "object"


def test_run_start_event_has_mode_serial_versions_and_safe_config_summary(tmp_path):
    r = Rig(tmp_path, adb_serial="SER9", farm_monster="wolf")
    r.rec.start(info=INFO)
    (e,) = r.events("run_start")
    assert e["mode"] == "level" and e["serial"] == "SER9" and e["package"] == r.cfg.package
    assert e["commit"] == "abc1234" and e["python"] == "3.12.0" and e["opencv"] == "4.9.0"
    cs = e["config"]
    assert cs["poll_interval_s"] == 1.5 and cs["stall_seconds"] == 120.0
    assert cs["hp_low_ratio"] == 0.3 and cs["heartbeat_interval_s"] == 60.0
    text = json.dumps(e)
    assert "ldplayer_path" not in text and "adb_path" not in text


def test_run_start_writes_an_initial_summary_with_a_null_exit(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    s = r.summary()
    assert s["run_id"] == "RUNX" and s["exit_code"] is None and s["ended_at"] is None
    assert s["state_changes"] == 0 and s["heartbeats"] == 0 and s["captures"] == 0


def test_state_event_on_every_change_with_actions_and_dwell(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    r.rec.step(res(State.FARMING))
    r.clock.t += 5
    r.rec.step(res(State.FARMING))                       # no change: no event
    r.clock.t += 7
    r.rec.step(res(State.DEAD, [Tap(1208, 328, "bot_go_now"), Wait(2.0)]))
    ev = r.events("state")
    assert len(ev) == 2
    assert ev[0]["from"] is None and ev[0]["to"] == "FARMING" and ev[0]["actions"] == []
    assert ev[1]["from"] == "FARMING" and ev[1]["to"] == "DEAD"
    assert ev[1]["dwell_s"] == 12.0
    assert ev[1]["actions"] == ["Tap(1208,328) bot_go_now", "Wait(2)"]


def test_summary_has_seconds_per_state_and_counts(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    r.rec.step(res(State.FARMING))
    r.clock.t += 10
    r.rec.step(res(State.DEAD))
    r.clock.t += 4
    r.rec.step(res(State.FARMING))
    r.clock.t += 3
    r.rec.write_summary()
    s = r.summary()
    assert s["seconds_per_state"] == {"FARMING": 13.0, "DEAD": 4.0}   # includes the open dwell
    assert s["state_changes"] == 3 and s["last_state"] == "FARMING"
    assert s["duration_s"] == 17.0


def test_capture_event_has_reason_and_file_name_only(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    r.rec.capture("unknown_screen", "20261203_101500_unknown_screen.png")
    (e,) = r.events("capture")
    assert e["reason"] == "unknown_screen" and e["file"] == "20261203_101500_unknown_screen.png"
    r.rec.write_summary()
    assert r.summary()["captures"] == 1


def test_capture_file_name_never_carries_a_directory(tmp_path):
    r = Rig(tmp_path)
    r.rec.capture("x", "/home/someone/captures/a.png")
    (e,) = r.events("capture")
    assert e["file"] == "a.png"


def test_heartbeat_every_interval_with_latency_and_driver_deltas(tmp_path):
    r = Rig(tmp_path, interval=60, ram=1234, driver_stats={"calls": 10, "screencap_salvaged": 0})
    r.rec.start(info=INFO)
    r.rec.step(res(State.FARMING, step_ms=100, screencap_ms=40))
    r.clock.t += 30
    r.rec.step(res(State.FARMING, step_ms=300, screencap_ms=60))
    assert r.events("heartbeat") == []                  # not due yet
    r.dstats.update({"calls": 25, "screencap_salvaged": 2})
    r.clock.t += 31
    r.rec.step(res(State.FARMING, step_ms=200, screencap_ms=50))
    (hb,) = r.events("heartbeat")
    assert hb["state"] == "FARMING" and hb["frames"] == 3
    assert hb["loop_ms_avg"] == 200.0 and hb["loop_ms_max"] == 300.0
    assert hb["screencap_ms_avg"] == 50.0 and hb["screencap_ms_max"] == 60.0
    assert hb["driver"] == {"calls": 15, "screencap_salvaged": 2}
    assert hb["free_ram_mb"] == 1234 and hb["adb_errors"] == 0
    # the window restarts
    r.clock.t += 61
    r.rec.step(res(State.FARMING, step_ms=10))
    hb2 = r.events("heartbeat")[1]
    assert hb2["frames"] == 1 and hb2["driver"] == {}
    assert r.summary()["heartbeats"] == 2


def test_heartbeat_omits_free_ram_when_unknown_and_counts_adb_errors(tmp_path):
    r = Rig(tmp_path, interval=10, ram=None)
    r.rec.start(info=INFO)
    r.rec.driver_event("adb_retry", step="plain", error="offline")
    r.rec.driver_event("adb_failure", error="x")
    r.rec.driver_event("screencap_salvaged")
    r.clock.t += 11
    r.rec.step(res(State.FARMING))
    (hb,) = r.events("heartbeat")
    assert "free_ram_mb" not in hb and hb["adb_errors"] == 2
    assert [e["kind"] for e in r.events()][1:4] == ["adb_retry", "adb_failure", "screencap_salvaged"]


def test_heartbeat_refreshes_the_summary(tmp_path):
    r = Rig(tmp_path, interval=10)
    r.rec.start(info=INFO)
    r.rec.step(res(State.FARMING))
    r.clock.t += 11
    r.rec.step(res(State.FARMING))
    assert r.summary()["heartbeats"] == 1 and r.summary()["exit_code"] is None


def test_summary_counts_driver_events_and_carries_driver_stats(tmp_path):
    r = Rig(tmp_path, driver_stats={"calls": 7})
    r.rec.start(info=INFO)
    r.rec.driver_event("adb_retry", step="plain", error="e")
    r.rec.driver_event("adb_retry", step="retry", error="e")
    r.rec.driver_event("screencap_retry", attempt=1, reason="r")
    r.rec.write_summary()
    s = r.summary()
    assert s["driver_stats"] == {"calls": 7}
    assert s["driver_events"] == {"adb_retry": 2, "screencap_retry": 1}


def test_alert_mirror(tmp_path):
    r = Rig(tmp_path)
    r.rec.alert("stalled", "EXP per minute is 0 (seconds below) state=FARMING n=620", 620, "FARMING")
    (e,) = r.events("alert")
    assert e["alert"] == "stalled" and e["n"] == 620 and e["state"] == "FARMING"
    assert "EXP per minute" in e["text"]


def test_halt_event_once_when_seen_and_not_repeated_at_the_end(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    r.rec.step(res(State.CHALLENGE, [Halt("death loop")], halt="death loop"))
    r.rec.finish(1, "death loop")
    assert len(r.events("halt")) == 1
    assert r.events("halt")[0]["reason"] == "death loop"
    s = r.summary()
    assert s["halt_reason"] == "death loop" and s["exit_code"] == 1


def test_driver_failure_gets_a_halt_event_at_the_end(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    r.rec.finish(2, "driver failure: adb unreachable after full recovery")
    (h,) = r.events("halt")
    assert h["driver_failure"] is True and "adb unreachable" in h["reason"]


def test_run_end_has_exit_reason_seconds_and_final_stats(tmp_path):
    r = Rig(tmp_path)
    r.counters = {"deaths": 2, "seconds": {"FARMING": 5.0}}
    r.rec.start(info=INFO)
    r.rec.step(res(State.FARMING))
    r.clock.t += 42
    r.rec.finish(0, None)
    (e,) = r.events("run_end")
    assert e["exit_code"] == 0 and e["reason"] is None and e["run_s"] == 42.0
    assert e["stats"]["deaths"] == 2
    assert r.events("halt") == []
    s = r.summary()
    assert s["exit_code"] == 0 and s["ended_at"] is not None and s["duration_s"] == 42.0
    assert s["counters"]["deaths"] == 2
    assert r.events()[-1]["kind"] == "run_end"


def test_finish_twice_writes_one_run_end(tmp_path):
    r = Rig(tmp_path)
    r.rec.start(info=INFO)
    r.rec.finish(0, None)
    r.rec.finish(0, None)
    assert len(r.events("run_end")) == 1


def test_recorder_never_raises_on_bad_inputs_or_a_dead_log(tmp_path):
    r = Rig(tmp_path)
    r.rec._summary_path = tmp_path            # a directory: the summary cannot be written
    r.rec.start(info=INFO)
    r.rec.step(object())                      # not a StepResult
    r.rec.step(res(State.FARMING))
    r.rec.driver_event("x", bad=object())
    r.rec.finish(0, None)


def test_counters_callback_that_raises_is_tolerated(tmp_path):
    r = Rig(tmp_path)
    r.rec._counters = lambda: 1 / 0
    r.rec.start(info=INFO)
    r.rec.finish(0, None)
    assert r.summary()["counters"] == {}


def test_read_free_ram_mb(tmp_path):
    p = tmp_path / "meminfo"
    p.write_text("MemTotal: 8000000 kB\nMemFree: 1 kB\nMemAvailable:    2048000 kB\n")
    assert read_free_ram_mb(p) == 2000
    assert read_free_ram_mb(tmp_path / "missing") is None
    p.write_text("garbage")
    assert read_free_ram_mb(p) is None
