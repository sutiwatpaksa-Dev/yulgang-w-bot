"""bot.control.service: preflight rules (pure) and ControlService (fake orchestrator)."""
import json

import pytest

from bot.control.procscan import BotProc
from bot.control.service import ControlService, preflight
from tests.test_control_common import FakeOrch, make_control_cfg
from tests.test_fleet_common import FakeClock


def view(**over):
    v = {"allowed": [0, 2], "states": {0: "idle", 2: "idle"}, "modes": {0: ("quest", "level"),
         2: ("quest", "level", "monster")}, "current_mode": {0: "quest", 2: "quest"},
         "aborted": None, "emulators": {0: True, 1: False, 2: True}, "foreign": False,
         "free_ram_mb": 3000, "start_min_free_ram_mb": 1000}
    v.update(over)
    return v


def start(i=2, **kw):
    return {"action": "start", "index": i, **kw}


# ---- preflight --------------------------------------------------------------------------------------

def test_preflight_ok():
    assert preflight(2, start(), view()) is None
    assert preflight(2, start(mode="level"), view()) is None


@pytest.mark.parametrize("i", [3, -1, None, "2", True])
def test_not_allowed(i):
    assert preflight(i, start(), view()) == "not_allowed"
    assert preflight(i, {"action": "stop"}, view()) == "not_allowed"


def test_main_needs_confirm():
    assert preflight(0, start(i=0), view()) == "main_not_confirmed"
    assert preflight(0, start(i=0, confirm_main=False), view()) == "main_not_confirmed"
    assert preflight(0, start(i=0, confirm_main="yes"), view()) == "main_not_confirmed"
    assert preflight(0, start(i=0, confirm_main=True), view()) is None


def test_stop_main_needs_no_confirm():
    assert preflight(0, {"action": "stop"}, view(states={0: "running", 2: "idle"})) is None


def test_aborted_blocks_start_but_not_stop():
    v = view(aborted="low_ram", states={0: "idle", 2: "running"})
    assert preflight(2, start(), v) == "aborted"
    assert preflight(2, {"action": "stop"}, v) is None


@pytest.mark.parametrize("state", ["queued", "booting", "running", "hung", "stopping", "backoff"])
def test_start_busy(state):
    assert preflight(2, start(), view(states={0: "idle", 2: state})) == "busy"


@pytest.mark.parametrize("state", ["idle", "stopped", "needs_human", "failed"])
def test_start_allowed_from(state):
    assert preflight(2, start(), view(states={0: "idle", 2: state})) is None


@pytest.mark.parametrize("mode", ["sell", "nope", "", 5])
def test_bad_mode(mode):
    assert preflight(2, start(mode=mode), view()) == "bad_mode"


def test_mode_must_be_in_instance_modes():
    assert preflight(0, start(i=0, confirm_main=True, mode="monster"), view()) == "bad_mode"


def test_emulator_not_running():
    assert preflight(2, start(), view(emulators={2: False})) == "emulator_not_running"
    assert preflight(2, start(), view(emulators={})) == "emulator_not_running"
    assert preflight(2, start(), view(emulators=None)) is None  # unreadable: allowed


def test_conflict_between_main_and_pilot_clone():
    assert preflight(0, start(i=0, confirm_main=True), view(emulators={0: True, 1: True})) \
        == "conflict_running"
    v = view(allowed=[1, 2], emulators={0: True, 1: True, 2: True}, states={1: "idle", 2: "idle"},
             modes={1: ("quest",), 2: ("quest",)}, current_mode={1: "quest", 2: "quest"})
    assert preflight(1, start(i=1), v) == "conflict_running"


def test_foreign_bot_blocks_start():
    assert preflight(2, start(), view(foreign=True)) == "foreign_bot"


def test_low_ram():
    assert preflight(2, start(), view(free_ram_mb=999)) == "low_ram"
    assert preflight(2, start(), view(free_ram_mb=1000)) is None
    assert preflight(2, start(), view(free_ram_mb=None)) is None


def test_stop_needs_something_to_stop():
    assert preflight(2, {"action": "stop"}, view()) == "not_running"
    for st in ("running", "hung", "queued", "backoff", "booting"):
        assert preflight(2, {"action": "stop"}, view(states={0: "idle", 2: st})) is None


def test_restart_of_live_bot_skips_ram_and_busy():
    v = view(states={0: "idle", 2: "running"}, free_ram_mb=500)
    assert preflight(2, {"action": "restart"}, v) is None
    assert preflight(2, {"action": "restart", "mode": "level"}, v) == "busy"  # mode only while stopped
    assert preflight(2, {"action": "restart", "mode": "quest"}, v) is None
    assert preflight(2, {"action": "restart"}, view(states={0: "idle", 2: "stopping"})) == "busy"


def test_restart_when_not_live_behaves_like_start():
    assert preflight(2, {"action": "restart"}, view(free_ram_mb=500)) == "low_ram"


# ---- ControlService -----------------------------------------------------------------------------------

class Rig:
    def __init__(self, tmp_path, indexes=(2,), states=None, ram=3000, emus=None, procs=None, **over):
        self.cfg = make_control_cfg(tmp_path, indexes, **over)
        self.orch = FakeOrch(self.cfg.active, states)
        self.clock = FakeClock()
        self.ram = ram
        self.emus = {2: True, 0: True} if emus is None else emus
        self.procs = procs or []
        self.counts = {"ram": 0, "emu": 0, "proc": 0}

        def free():
            self.counts["ram"] += 1
            return self.ram

        def emu():
            self.counts["emu"] += 1
            if self.emus is None:
                raise RuntimeError("x")
            return self.emus

        def scan():
            self.counts["proc"] += 1
            return self.procs

        self.svc = ControlService(self.cfg, self.orch, free_ram=free, emu_reader=emu,
                                  proc_scanner=scan, clock=self.clock, wall=self.clock.wall)
        self.svc.sample()
        self.svc.drain()


def test_submit_queues_and_drain_applies(tmp_path):
    r = Rig(tmp_path)
    assert r.svc.submit({"action": "start", "index": 2, "mode": "level"}) == (True, None)
    assert r.orch.calls == []  # only the orchestrator thread touches the orchestrator
    r.svc.drain()
    assert r.orch.calls == [("start", 2, "level")]
    assert r.svc.state()["instances"][0]["state"] == "queued"


def test_second_command_for_same_instance_is_busy_until_drained(tmp_path):
    r = Rig(tmp_path)
    assert r.svc.submit({"action": "start", "index": 2})[0]
    assert r.svc.submit({"action": "start", "index": 2}) == (False, "busy")
    r.svc.drain()
    assert r.svc.submit({"action": "start", "index": 2}) == (False, "busy")  # queued now


def test_submit_refusals(tmp_path):
    r = Rig(tmp_path, emus={2: False})
    assert r.svc.submit({"action": "start", "index": 2}) == (False, "emulator_not_running")
    assert r.svc.submit({"action": "start", "index": 7}) == (False, "not_allowed")
    assert r.svc.submit({"action": "bogus", "index": 2}) == (False, "bad_request")
    assert r.svc.submit("x") == (False, "bad_request")
    r.svc.drain()
    assert r.orch.calls == []


def test_main_start_requires_confirm(tmp_path):
    r = Rig(tmp_path, indexes=(0, 2))
    assert r.svc.submit({"action": "start", "index": 0}) == (False, "main_not_confirmed")
    assert r.svc.submit({"action": "start", "index": 0, "confirm_main": True}) == (True, None)


def test_sell_mode_always_refused(tmp_path):
    r = Rig(tmp_path)
    assert r.svc.submit({"action": "start", "index": 2, "mode": "sell"}) == (False, "bad_mode")


def test_low_ram_and_unreadable_ram(tmp_path):
    r = Rig(tmp_path, ram=900)
    assert r.svc.submit({"action": "start", "index": 2}) == (False, "low_ram")
    r2 = Rig(tmp_path / "b", ram=None)
    assert r2.svc.submit({"action": "start", "index": 2})[0]
    assert "ram_unreadable" in r2.svc.state()["warnings"]


def test_foreign_bot_and_fleet_cli_detected(tmp_path):
    r = Rig(tmp_path, procs=[BotProc(5, "foreign")])
    assert r.svc.submit({"action": "start", "index": 2}) == (False, "foreign_bot")
    r.svc.drain()
    assert r.svc.state()["foreign"] is True
    r2 = Rig(tmp_path / "c", procs=[BotProc(6, "fleet_cli")])
    assert r2.svc.submit({"action": "start", "index": 2}) == (False, "foreign_bot")


def test_our_own_bot_process_is_not_foreign(tmp_path):
    r = Rig(tmp_path, states={2: "running"}, procs=[BotProc(5, "control", 2)])
    assert r.svc.state()["foreign"] is False


def test_unlisted_control_process_is_foreign(tmp_path):
    r = Rig(tmp_path, procs=[BotProc(5, "control", 9)])
    assert r.svc.state()["foreign"] is True


def test_stop_all_stops_every_live_instance(tmp_path):
    r = Rig(tmp_path, indexes=(0, 2), states={0: "running", 2: "running"})
    assert r.svc.submit({"action": "stop_all"}) == (True, None)
    r.svc.drain()
    assert r.orch.calls == [("stop", 0), ("stop", 2)]


def test_clear_abort(tmp_path):
    r = Rig(tmp_path)
    r.orch.aborted = "low_ram"
    r.svc.drain()
    assert r.svc.state()["aborted"] == "low_ram"
    assert r.svc.submit({"action": "clear_abort"}) == (True, None)
    r.svc.drain()
    assert r.orch.calls == [("clear_abort",)]
    assert r.svc.state()["aborted"] is None


def test_state_rows_and_button_reasons(tmp_path):
    r = Rig(tmp_path, indexes=(0, 2), states={2: "running"}, emus={0: True, 2: True, 1: False})
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "status.json").write_text(json.dumps({"state": "FARMING", "online": True,
                                               "exp_per_min": 120, "level": 14}), encoding="utf-8")
    r.svc.drain()
    st = r.svc.state()
    assert st["machine_id"] == "pc1" and st["free_ram_mb"] == 3000
    row = {x["index"]: x for x in st["instances"]}
    assert row[0]["is_main"] is True and row[2]["is_main"] is False
    assert row[2]["label"] == "inst2" and row[2]["game_state"] == "FARMING"
    assert row[2]["level"] == 14 and row[0]["level"] is None
    assert row[2]["online"] is True and row[2]["emulator"] is True
    assert row[2]["modes"] == ["quest", "level", "monster"] and row[2]["mode"] == "quest"
    assert row[2]["can"] == {"start": "busy", "stop": None, "restart": None}
    assert row[0]["can"] == {"start": None, "stop": "not_running", "restart": None}
    assert st["counts"] == {"idle": 1, "running": 1}


def test_status_of_a_stopped_bot_is_not_shown_as_live(tmp_path):
    r = Rig(tmp_path)
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "status.json").write_text(json.dumps({"state": "FARMING", "online": True}),
                                   encoding="utf-8")
    r.svc.drain()
    assert r.svc.state()["instances"][0]["game_state"] is None  # idle: stale file


def test_alerts_merged_into_state(tmp_path):
    r = Rig(tmp_path)
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "alerts.log").write_text("2026-12-02 10:00:00,000 halt | Bot halted\n", encoding="utf-8")
    r.clock.advance(10)
    r.svc.sample()
    r.svc.drain()
    al = r.svc.state()["alerts"]
    assert al[0]["kind"] == "halt" and al[0]["source"] == "inst2"


def test_sample_intervals(tmp_path):
    r = Rig(tmp_path)
    assert r.counts == {"ram": 1, "emu": 1, "proc": 1}
    r.clock.advance(4)
    r.svc.sample()
    assert r.counts == {"ram": 1, "emu": 1, "proc": 1}
    r.clock.advance(1.5)
    r.svc.sample()
    assert r.counts == {"ram": 1, "emu": 1, "proc": 2}
    r.clock.advance(5)
    r.svc.sample()
    assert r.counts == {"ram": 1, "emu": 2, "proc": 3}
    r.clock.advance(20)
    r.svc.sample()
    assert r.counts["ram"] == 2


def test_sampler_errors_never_propagate(tmp_path):
    r = Rig(tmp_path)
    r.emus = None
    r.clock.advance(60)
    r.svc.sample()  # emulator reader raises: swallowed
    assert r.svc.state()["instances"][0]["emulator"] is None
    assert "emulators_unreadable" in r.svc.state()["warnings"]


def test_log_tail_and_capture_path(tmp_path):
    r = Rig(tmp_path)
    assert r.svc.log_tail(2, 5) == []
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "bot.log").write_text("\n".join(f"l{i}" for i in range(300)) + "\n", encoding="utf-8")
    assert len(r.svc.log_tail(2, 1000)) == 200  # capped
    assert r.svc.log_tail(2, 2) == ["l298", "l299"]
    assert r.svc.log_tail(2, 0) == ["l299"]
    assert r.svc.capture_path(2) is None
    c = r.cfg.paths.captures_dir(2)
    c.mkdir(parents=True)
    (c / "a.png").write_bytes(b"x")
    assert r.svc.capture_path(2) == c / "a.png"
    assert r.svc.is_allowed(2) and not r.svc.is_allowed(3)


def test_cached_free_ram(tmp_path):
    r = Rig(tmp_path, ram=1234)
    assert r.svc.cached_free_ram() == 1234


def test_tasks_validated_by_preflight():
    assert preflight(2, start(tasks={"reputation": False}), view()) is None
    for bad in ({"nope": True}, {"reputation": "yes"}, ["reputation"]):
        assert preflight(2, start(tasks=bad), view()) == "bad_tasks"


# ---- A: per-screen problem level (docs/panel-overview-design.md §3) --------------------------------

def _problem(r):
    return r.svc.state()["instances"][0]["problem"]


def _write_alert(r, kind, age_s):
    from datetime import datetime
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True, exist_ok=True)
    at = datetime.fromtimestamp(r.clock.wall() - age_s).strftime("%Y-%m-%d %H:%M:%S,000")
    with open(d / "alerts.log", "a", encoding="utf-8") as f:
        f.write(f"{at} {kind} | text of {kind}\n")
    r.clock.advance(10)
    r.svc.sample()
    r.svc.drain()


@pytest.mark.parametrize("state", ["needs_human", "failed", "hung"])
def test_problem_critical_by_state(tmp_path, state):
    r = Rig(tmp_path, states={2: state})
    p = _problem(r)
    assert p["level"] == "critical" and p["kind"] == state


@pytest.mark.parametrize("kind", ["halt", "driver_failure"])
def test_problem_critical_by_last_alert(tmp_path, kind):
    r = Rig(tmp_path, states={2: "running"})
    r.orch.rows[2]["last_alert"] = kind
    r.svc.drain()
    assert _problem(r)["level"] == "critical"


def test_problem_none_when_healthy(tmp_path):
    r = Rig(tmp_path, states={2: "running"})
    assert _problem(r) is None
    r2 = Rig(tmp_path / "b", states={2: "idle"})
    assert _problem(r2) is None  # not started is not a problem


def test_problem_warn_backoff(tmp_path):
    r = Rig(tmp_path, states={2: "backoff"})
    assert _problem(r)["level"] == "warn"


@pytest.mark.parametrize("kind", ["no_signal", "stalled", "no_progress", "state_stuck", "disconnected", "maintenance"])
def test_problem_warn_recent_alert(tmp_path, kind):
    r = Rig(tmp_path, states={2: "running"})
    _write_alert(r, kind, 60)
    p = _problem(r)
    assert p["level"] == "warn" and p["kind"] == kind and kind in p["text"] or p["text"]


def test_problem_warn_alert_expires_after_15_minutes(tmp_path):
    r = Rig(tmp_path, states={2: "running"})
    _write_alert(r, "no_signal", 16 * 60)
    assert _problem(r) is None


def test_problem_cleared_by_newer_back_online(tmp_path):
    r = Rig(tmp_path, states={2: "running"})
    _write_alert(r, "disconnected", 120)
    _write_alert(r, "back_online", 30)
    assert _problem(r) is None


# ---- B: start all (docs/panel-overview-design.md §4) -------------------------------------------------

def test_start_all_queues_every_startable_screen_but_never_main(tmp_path):
    r = Rig(tmp_path, indexes=(0, 2, 5), emus={0: True, 2: True, 5: True})
    assert r.svc.submit({"action": "start_all"}) == (True, None)
    assert r.orch.calls == []
    r.svc.drain()
    assert sorted(c[1] for c in r.orch.calls if c[0] == "start") == [2, 5]
    assert r.svc.state()["start_all"] == {"started": 2, "skipped": {}}


def test_start_all_skips_busy_and_refused_with_reasons(tmp_path):
    r = Rig(tmp_path, indexes=(2, 5, 6), states={5: "running"}, emus={2: True, 5: True, 6: False})
    r.svc.submit({"action": "start_all"})
    r.svc.drain()
    assert [c[1] for c in r.orch.calls if c[0] == "start"] == [2]
    assert r.svc.state()["start_all"] == {"started": 1, "skipped": {"busy": 1, "emulator_not_running": 1}}


def test_start_all_refused_when_aborted_or_low_ram(tmp_path):
    r = Rig(tmp_path, indexes=(2,))
    r.orch.aborted = "low_ram"
    r.svc.drain()
    assert r.svc.submit({"action": "start_all"}) == (False, "aborted")
    r2 = Rig(tmp_path / "b", indexes=(2,), ram=100)
    r2.svc.submit({"action": "start_all"})
    r2.svc.drain()
    assert r2.orch.calls == []
    assert r2.svc.state()["start_all"]["skipped"] == {"low_ram": 1}


def test_stop_all_also_clears_queued_screens(tmp_path):
    r = Rig(tmp_path, indexes=(2, 5))
    r.svc.submit({"action": "start_all"})
    r.svc.drain()
    r.svc.submit({"action": "stop_all"})
    r.svc.drain()
    assert {c[1] for c in r.orch.calls if c[0] == "stop"} == {2, 5}


# ---- C: add screen through the service -----------------------------------------------------------------

def test_service_add_screen_refuses_without_adb(tmp_path):
    r = Rig(tmp_path)
    assert r.svc.add_options()["serials"] is None
    ok, reason = r.svc.add_screen({"index": 43, "label": "b", "serial": "S", "bot_config": "x"})
    assert not ok


def _row_with_status(tmp_path, status, declared=None, monkeypatch=None):
    r = Rig(tmp_path, indexes=(0, 2), states={2: "running"}, emus={0: True, 2: True})
    if monkeypatch is not None:
        monkeypatch.setattr(type(r.cfg), "declared_class", lambda self, i: declared)
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "status.json").write_text(json.dumps(status), encoding="utf-8")
    r.svc.drain()
    return {x["index"]: x for x in r.svc.state()["instances"]}[2]


def test_class_read_from_the_game_wins_over_declared(tmp_path, monkeypatch):
    row = _row_with_status(tmp_path, {"state": "FARMING", "char_class": "sword"}, declared="healer", monkeypatch=monkeypatch)
    assert row["char_class"] == "sword" and row["class_source"] == "read" and row["class_mismatch"] is True
    assert row["class_blocked"] == ["skills", "qi_upgrade"]


def test_class_declared_only_and_unknown(tmp_path, monkeypatch):
    row = _row_with_status(tmp_path, {"state": "FARMING"}, declared="healer", monkeypatch=monkeypatch)
    assert (row["char_class"], row["class_source"], row["class_mismatch"], row["class_blocked"]) == ("healer", "declared", False, [])
    row = _row_with_status(tmp_path / "b", {"state": "FARMING"}, monkeypatch=monkeypatch)
    assert (row["char_class"], row["class_source"], row["class_blocked"]) == (None, None, None)


def test_odd_class_value_in_status_is_ignored(tmp_path):
    row = _row_with_status(tmp_path, {"state": "FARMING", "char_class": "wizard"})
    assert row["char_class"] is None
