"""FleetOrchestrator interactive mode (autostart=False) used by the control panel."""
import yaml

from bot.fleet.errors import FleetError
from bot.fleet.orchestrator import FleetOrchestrator
from tests.test_fleet_common import (FakeClock, FakePopen, make_cfg, write_instance_status)
import pytest


class Rig:
    def __init__(self, tmp_path, n=3, mp=2, stagger=30, ram=lambda: 8000, **over):
        self.tmp = tmp_path
        self.cfg = make_cfg(tmp_path, instances=list(range(1, n + 1)), count=n,
                            max_parallel=mp, stagger_s=stagger, **over)
        self.clock = FakeClock()
        self.popen = FakePopen()
        self.alerts = []
        self.ram = ram
        self.orch = FleetOrchestrator(
            self.cfg, popen=self.popen, clock=self.clock, sleep=self.clock.sleep,
            wall=self.clock.wall, free_ram=lambda: self.ram(), alert=self.alerts.append,
            python="py", autostart=False)

    @property
    def states(self):
        return self.orch.states()

    def step(self, s=1.0, beat=True):
        self.clock.advance(s)
        if beat:
            for i, st in self.states.items():
                if st in ("running", "hung", "stopping"):
                    write_instance_status(self.cfg, i, self.clock)
        self.orch.tick()


def test_default_is_still_autostart(tmp_path):
    cfg = make_cfg(tmp_path)
    o = FleetOrchestrator(cfg, popen=FakePopen(), clock=FakeClock(), alert=lambda k: None)
    assert set(o.states().values()) == {"queued"}


def test_interactive_instances_start_idle_and_nothing_launches(tmp_path):
    r = Rig(tmp_path)
    assert set(r.states.values()) == {"idle"}
    for _ in range(5):
        r.step(10)
    assert not r.popen.procs
    assert set(r.states.values()) == {"idle"}
    assert not (tmp_path / "runtime" / "fleet" / "1" / "bot.yaml").exists()


def test_request_start_renders_with_mode_and_launches(tmp_path):
    r = Rig(tmp_path)
    assert r.orch.request_start(1, "level") is True
    assert r.states[1] == "queued"
    r.step(1)
    assert r.states[1] == "running"
    raw = yaml.safe_load((tmp_path / "runtime/fleet/1/bot.yaml").read_text(encoding="utf-8"))
    assert raw["mode"] == "level"
    assert r.orch.snapshot()[0]["mode"] == "level"


def test_start_respects_stagger_and_max_parallel(tmp_path):
    r = Rig(tmp_path, n=3, mp=1, stagger=30)
    r.orch.request_start(1)
    r.orch.request_start(2)
    r.step(1)
    assert r.states[1] == "running" and r.states[2] == "queued"
    r.step(100)
    assert r.states[2] == "queued"  # max_parallel = 1
    r.popen.last(1).exit(0)
    r.step(1)
    assert r.states[1] == "stopped"
    r.step(1)
    assert r.states[2] == "running"


def test_request_start_refused_from_live_states(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1)
    assert r.orch.request_start(1) is False  # queued
    r.step(1)
    assert r.orch.request_start(1) is False  # running


def test_request_start_not_allowed_index(tmp_path):
    r = Rig(tmp_path)
    with pytest.raises(FleetError):
        r.orch.request_start(0)
    with pytest.raises(FleetError):
        r.orch.request_start(9)


def test_stop_running_instance_writes_stop_file_then_stopped(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1)
    r.step(1)
    assert r.orch.request_stop_instance(1) is True
    assert r.states[1] == "stopping"
    assert (tmp_path / "runtime/fleet/1/stop").exists()
    r.popen.last(1).exit(0)
    r.step(1)
    assert r.states[1] == "stopped"
    assert r.orch.snapshot()[0]["last_exit"] == 0


def test_stop_is_killed_after_grace(tmp_path):
    r = Rig(tmp_path, stop_grace_s=60)
    r.orch.request_start(1)
    r.step(1)
    r.orch.request_stop_instance(1)
    r.step(30)
    assert not r.popen.last(1).killed
    r.step(40)
    assert r.popen.last(1).killed
    assert r.states[1] == "stopped"
    assert r.orch.snapshot()[0]["last_exit"] == -9


def test_stop_queued_goes_stopped_without_process(tmp_path):
    r = Rig(tmp_path, n=2, mp=1)
    r.orch.request_start(1)
    r.orch.request_start(2)
    r.step(1)
    assert r.states[2] == "queued"
    r.orch.request_stop_instance(2)
    assert r.states[2] == "stopped"
    assert not r.popen.for_index(2)


def test_stop_on_idle_is_a_noop(tmp_path):
    r = Rig(tmp_path)
    assert r.orch.request_stop_instance(1) is False
    assert r.states[1] == "idle"


def test_restart_stops_then_queues_again(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1, "quest")
    r.step(1)
    assert r.orch.request_restart(1) is True
    assert r.states[1] == "stopping"
    r.popen.last(1).exit(0)
    r.step(1)
    r.step(31)  # the stagger applies to restarts too
    assert len(r.popen.for_index(1)) == 2
    assert r.states[1] == "running"
    assert not (tmp_path / "runtime/fleet/1/stop").exists()


def test_stop_after_restart_request_cancels_the_restart(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1)
    r.step(1)
    r.orch.request_restart(1)
    r.orch.request_stop_instance(1)
    r.popen.last(1).exit(0)
    r.step(1)
    r.step(5)
    assert r.states[1] == "stopped"
    assert len(r.popen.for_index(1)) == 1


def test_restart_from_stopped_just_starts(tmp_path):
    r = Rig(tmp_path)
    assert r.orch.request_restart(1) is True  # idle -> start
    assert r.states[1] == "queued"


def test_needs_human_never_restarts_but_can_be_started_by_hand(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1)
    r.step(1)
    r.popen.last(1).exit(1)
    r.step(1)
    assert r.states[1] == "needs_human"
    r.step(500)
    assert len(r.popen.for_index(1)) == 1
    assert r.orch.request_start(1) is True
    r.step(1)
    assert len(r.popen.for_index(1)) == 2


def test_failed_exit3_and_driver_failure_backoff(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1)
    r.step(1)
    r.popen.last(1).exit(3)
    r.step(1)
    assert r.states[1] == "failed"
    assert r.orch.snapshot()[0]["last_exit"] == 3
    assert r.orch.request_start(1) is True
    r.step(31)
    r.popen.last(1).exit(2)
    r.step(1)
    assert r.states[1] == "backoff"


def test_abort_is_latched_until_clear_abort(tmp_path):
    r = Rig(tmp_path)
    r.orch.request_start(1)
    r.step(1)
    r.ram = lambda: 100
    r.step(31)
    assert r.orch.aborted == "low_ram"
    assert r.alerts == ["low_ram"]
    assert r.states[1] == "stopping"
    r.popen.last(1).exit(0)
    r.step(1)
    assert r.states[1] == "stopped"
    assert r.orch.request_start(1) is False  # latched
    r.ram = lambda: 8000
    r.step(60)
    assert r.orch.aborted == "low_ram"
    r.orch.clear_abort()
    assert r.orch.aborted is None
    assert r.orch.request_start(1) is True
    r.step(1)
    assert r.states[1] == "running"


def test_snapshot_rows(tmp_path):
    r = Rig(tmp_path)
    snap = r.orch.snapshot()
    assert [x["index"] for x in snap] == [1, 2, 3]
    assert set(snap[0]) >= {"index", "state", "exp_per_min", "uptime_s", "restarts",
                            "last_alert", "last_exit", "mode"}
    assert snap[0]["last_exit"] is None and snap[0]["mode"] is None


def test_serve_does_not_exit_when_all_idle_and_stops_gracefully(tmp_path):
    r = Rig(tmp_path)
    calls = {"drain": 0, "n": 0}

    def drain():
        calls["drain"] += 1
        if calls["drain"] == 1:
            r.orch.request_start(1)

    def should_stop():
        calls["n"] += 1
        return calls["n"] > 6

    # the fake process exits once it receives the stop file
    orig_sleep = r.orch._sleep

    def sleep(s):
        orig_sleep(s)
        for p in r.popen.procs:
            if (tmp_path / "runtime/fleet/1/stop").exists() and p.returncode is None:
                p.exit(0)
        write_instance_status(r.cfg, 1, r.clock)

    r.orch._sleep = sleep
    code = r.orch.serve(should_stop, drain)
    assert code == 0
    assert calls["drain"] >= 5
    assert r.states[1] == "stopped"
    assert len(r.popen.for_index(1)) == 1


def test_serve_returns_immediately_when_nothing_holds_a_slot(tmp_path):
    r = Rig(tmp_path)
    assert r.orch.serve(lambda: True) == 0


class FakeAdopted:
    def __init__(self):
        self.code = None
        self.killed = False

    def poll(self):
        return self.code

    def kill(self):
        self.killed = True
        self.code = -9


def test_adopt_running_process(tmp_path):
    r = Rig(tmp_path)
    p = FakeAdopted()
    r.orch.adopt(1, p)
    assert r.states[1] == "running"
    r.step(1)
    assert r.states[1] == "running"
    assert not r.popen.procs
    r.orch.request_stop_instance(1)
    p.code = 0
    r.step(1)
    assert r.states[1] == "stopped"


def test_adopt_keeps_existing_stop_file_logic_and_exit_policy(tmp_path):
    r = Rig(tmp_path)
    p = FakeAdopted()
    r.orch.adopt(2, p)
    r.step(1)
    p.code = 1
    r.step(1)
    assert r.states[2] == "needs_human"


def test_fleet_render_mode_override(tmp_path):
    cfg = make_cfg(tmp_path)
    raw = yaml.safe_load(cfg.render(1, "level").read_text(encoding="utf-8"))
    assert raw["mode"] == "level"
    raw = yaml.safe_load(cfg.render(1).read_text(encoding="utf-8"))
    assert raw["mode"] == "quest"
