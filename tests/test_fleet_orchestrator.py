"""FleetOrchestrator with a fake Popen, fake clock, fake RAM reader and fake manager."""
import json
import os
import random
from pathlib import Path

import pytest

from bot.fleet.errors import FleetError
from bot.fleet.orchestrator import ABORT_TEXT, FleetOrchestrator
from tests.test_fleet_common import (FakeClock, FakeManager, FakePopen, make_cfg,
                                     write_instance_status)


class Rig:
    def __init__(self, tmp_path, n=4, mp=2, stagger=60, manager=None, ram=lambda: 8000,
                 python="/opt/py/bin/python", **over):
        self.tmp = tmp_path
        self.cfg = make_cfg(tmp_path, instances=list(range(1, n + 1)), count=n, max_parallel=mp,
                            stagger_s=stagger, **over)
        self.clock = FakeClock()
        self.popen = FakePopen()
        self.alerts: list[str] = []
        self.ram = ram
        self.manager = manager
        self.orch = FleetOrchestrator(
            self.cfg, popen=self.popen, clock=self.clock, sleep=self.clock.sleep,
            wall=self.clock.wall, free_ram=lambda: self.ram(), manager=manager,
            alert=self.alerts.append, python=python)

    @property
    def states(self):
        return self.orch.states()

    def beat(self, ids=None, **kw):
        for i in ids or self.cfg.active:
            write_instance_status(self.cfg, i, self.clock, **kw)

    def step(self, s=1.0, beat=True, **kw):
        self.clock.advance(s)
        if beat:
            self.beat(**kw)
        self.orch.tick()

    def run_for(self, seconds, step=1.0, beat=True):
        t_end = self.clock.now + seconds
        while self.clock.now < t_end:
            self.step(step, beat=beat)


# ---- command line ---------------------------------------------------------------------------

def test_command_line_is_argv_with_relative_paths(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.orch.tick()
    p = r.popen.last(1)
    assert p.argv == ["/opt/py/bin/python", "-m", "bot",
                      "--config", "runtime/fleet/1/bot.yaml",
                      "--log-dir", "runtime/fleet/1/logs",
                      "--capture-dir", "runtime/fleet/1/captures",
                      "--stop-file", "runtime/fleet/1/stop"]
    assert p.cwd == str(tmp_path)


def test_launch_prefix_is_prepended(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, launch_prefix=["wsl.exe", "-d", "Ubuntu-24.04", "--"])
    r.orch.tick()
    assert r.popen.last(1).argv[:5] == ["wsl.exe", "-d", "Ubuntu-24.04", "--", "/opt/py/bin/python"]


def test_tick_renders_instance_config(tmp_path):
    r = Rig(tmp_path, n=2, mp=2)
    r.orch.tick()
    assert (tmp_path / "runtime" / "fleet" / "1" / "bot.yaml").is_file()


# ---- stagger and max_parallel ------------------------------------------------------------------

def test_stagger_and_max_parallel(tmp_path):
    r = Rig(tmp_path, n=4, mp=2, stagger=60)
    r.step(0)
    assert len(r.popen.for_index(1)) == 1 and not r.popen.for_index(2)
    r.step(30)
    assert not r.popen.for_index(2)
    r.step(30)
    assert len(r.popen.for_index(2)) == 1
    r.step(200)
    assert len(r.popen.procs) == 2  # max_parallel = 2: the rest stay queued
    assert r.states[3] == r.states[4] == "queued"
    r.popen.last(1).exit(0)
    r.step(1)
    assert r.states[1] == "stopped"
    assert len(r.popen.for_index(3)) == 1  # slot freed, stagger already satisfied
    assert r.states[4] == "queued"


def test_launches_are_spaced_by_stagger_even_with_free_slots(tmp_path):
    r = Rig(tmp_path, n=3, mp=3, stagger=45)
    started = {}
    for _ in range(200):
        r.step(1)
        for i in (1, 2, 3):
            if i not in started and r.popen.for_index(i):
                started[i] = r.clock.now
    assert started[2] - started[1] >= 45 and started[3] - started[2] >= 45


def test_auto_max_parallel_uses_calibration(tmp_path):
    cfg_root = tmp_path
    r = Rig(cfg_root, n=4, mp="auto", stagger=30)
    r.cfg.paths.fleet_dir.mkdir(parents=True, exist_ok=True)
    r.cfg.paths.calibration.write_text(json.dumps({"max_parallel": 3}), encoding="utf-8")
    r.orch = FleetOrchestrator(r.cfg, popen=r.popen, clock=r.clock, sleep=r.clock.sleep,
                               wall=r.clock.wall, free_ram=lambda: 8000, manager=None,
                               alert=r.alerts.append, python="py")
    r.run_for(300)
    assert len({r.popen.index_of(p) for p in r.popen.procs}) == 3


# ---- exit codes ---------------------------------------------------------------------------------

def test_exit2_restarts_with_exponential_backoff_capped(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, stagger=30)
    r.step(0)
    delays = []
    for _ in range(7):
        r.run_for(100)  # healthy for a while (less than the reset threshold)
        n_before = len(r.popen.procs)
        r.popen.last(1).exit(2)
        t_exit = r.clock.now
        r.orch.tick()
        assert r.states[1] == "backoff"
        while len(r.popen.procs) == n_before:
            r.step(1)
        delays.append(r.clock.now - t_exit)
    assert delays == [60, 120, 240, 480, 900, 900, 900]
    assert r.orch.restarts(1) == 7


def test_backoff_resets_after_a_long_healthy_run(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, stagger=30)
    r.step(0)
    r.run_for(100)
    r.popen.last(1).exit(2)
    r.orch.tick()
    while len(r.popen.procs) < 2:
        r.step(1)
    r.run_for(700, step=5)  # healthy longer than the reset threshold
    t = r.clock.now
    r.popen.last(1).exit(2)
    r.orch.tick()
    while len(r.popen.procs) < 3:
        r.step(1)
    assert r.clock.now - t == 60


def test_exit1_is_halt_never_restarted_needs_human(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.popen.last(1).exit(1)
    r.orch.tick()
    assert r.states[1] == "needs_human"
    r.run_for(5000, step=50)
    assert len(r.popen.procs) == 1 and r.states[1] == "needs_human"
    assert r.orch.last_alert(1) == "halt"


def test_exit3_is_config_error_failed_never_restarted(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.popen.last(1).exit(3)
    r.orch.tick()
    assert r.states[1] == "failed"
    r.run_for(2000, step=50)
    assert len(r.popen.procs) == 1


def test_exit0_is_stopped_no_restart(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.popen.last(1).exit(0)
    r.orch.tick()
    assert r.states[1] == "stopped"
    r.run_for(2000, step=50)
    assert len(r.popen.procs) == 1


def test_unknown_exit_code_is_restarted_like_a_driver_failure(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.popen.last(1).exit(-11)
    r.orch.tick()
    assert r.states[1] == "backoff"


def test_stop_file_is_removed_before_every_start(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    stop = r.cfg.paths.stop_file(1)
    stop.parent.mkdir(parents=True, exist_ok=True)
    stop.write_text("stop")
    r.orch.tick()
    assert not stop.exists()


# ---- health: hung ---------------------------------------------------------------------------------

def test_stale_status_hung_stop_file_then_kill_then_restart(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, stagger=30)
    r.step(0)
    proc = r.popen.last(1)
    r.step(1)  # fresh status written
    r.clock.advance(31)  # > 3 x 10 s without an update
    r.orch.tick()
    assert r.states[1] == "hung"
    assert r.cfg.paths.stop_file(1).exists()
    assert not proc.killed
    r.clock.advance(20)
    r.orch.tick()
    assert not proc.killed  # still inside the grace period
    r.clock.advance(20)
    r.orch.tick()
    assert proc.killed
    assert r.states[1] == "backoff"
    assert r.orch.last_alert(1) == "hung"
    while len(r.popen.procs) < 2:
        r.step(1)
    assert not r.cfg.paths.stop_file(1).exists()  # the new process must not see the old stop file
    assert r.orch.restarts(1) == 1


def test_hung_process_that_exits_on_the_stop_file_is_restarted_without_kill(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, stagger=30)
    r.step(0)
    proc = r.popen.last(1)
    r.step(1)
    r.clock.advance(31)
    r.orch.tick()
    assert r.states[1] == "hung"
    proc.exit(0)  # reacted to the stop file
    r.clock.advance(1)
    r.orch.tick()
    assert not proc.killed
    assert r.states[1] == "backoff"


def test_missing_status_file_is_tolerated_for_the_startup_grace(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.run_for(60, beat=False)
    assert r.states[1] == "running"
    r.run_for(100, beat=False)
    assert r.states[1] in ("hung", "backoff")


def test_old_status_file_from_a_previous_run_is_ignored(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    write_instance_status(r.cfg, 1, r.clock, ago=10_000)
    r.step(0, beat=False)
    r.run_for(30, beat=False)
    assert r.states[1] == "running"  # the stale file was removed at spawn; startup grace applies


def test_corrupt_status_file_counts_as_missing(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.run_for(5)
    (r.cfg.paths.instance_dir(1) / "logs" / "status.json").write_text("{not json")
    r.run_for(20, beat=False)
    assert r.states[1] == "running"  # a torn read is not hung by itself


# ---- abort conditions --------------------------------------------------------------------------------

def test_abort_on_low_ram_before_anything_starts(tmp_path):
    r = Rig(tmp_path, n=3, mp=3, ram=lambda: 1000)
    r.orch.tick()
    assert r.popen.procs == []
    assert r.alerts == ["low_ram"]
    for i in (1, 2, 3):
        assert r.cfg.paths.stop_file(i).exists()
    r.run_for(200, step=10)
    assert r.alerts == ["low_ram"]  # alerted ONCE
    assert r.orch.aborted == "low_ram"
    assert all(s in ("stopped",) for s in r.states.values())


def test_abort_on_ram_drop_stops_running_instances_gracefully(tmp_path):
    level = {"v": 8000}
    r = Rig(tmp_path, n=2, mp=2, stagger=30, ram=lambda: level["v"])
    r.run_for(100)
    assert len(r.popen.procs) == 2
    level["v"] = 900
    r.run_for(40)
    assert r.alerts == ["low_ram"]
    for i in (1, 2):
        assert r.cfg.paths.stop_file(i).exists()
        assert r.states[i] == "stopping"
        assert not r.popen.last(i).killed
    for i in (1, 2):
        r.popen.last(i).exit(0)
    r.step(1)
    assert set(r.states.values()) == {"stopped"}
    r.run_for(500, step=10)
    assert len(r.popen.procs) == 2  # nothing restarted after an abort


def test_stopping_instance_that_ignores_the_stop_file_is_killed_after_grace(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.orch.request_stop()
    p = r.popen.last(1)
    r.step(10)
    assert not p.killed
    r.step(100)
    assert p.killed and r.states[1] == "stopped"


def test_ram_reader_none_disables_ram_abort(tmp_path):
    r = Rig(tmp_path, n=2, mp=2, stagger=30, ram=lambda: None)
    r.run_for(100)
    assert r.orch.ram_disabled is True
    assert r.orch.aborted is None and len(r.popen.procs) == 2


def test_ram_exactly_at_limit_is_fine(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, ram=lambda: 1500)
    r.run_for(100)
    assert r.orch.aborted is None


def _storm_rig(tmp_path, **over):
    return Rig(tmp_path, n=3, mp=3, stagger=30, **over)


def _disconnect(r, i):
    """Instance i reports one more `disconnected` alert; everyone else just keeps beating."""
    r.beat([j for j in r.cfg.active if j != i])
    r.beat([i], counters={"disconnected": 1}, last_alert={"kind": "disconnected", "at": "x"})
    r.orch.tick()


def test_disconnect_storm_aborts(tmp_path):
    r = _storm_rig(tmp_path)
    r.run_for(100)
    assert len(r.popen.procs) == 3
    for i in (1, 2, 3):  # 3 disconnect events within the 300 s window (n=3)
        r.clock.advance(10)
        _disconnect(r, i)
    assert r.orch.aborted == "disconnect_storm"
    assert r.alerts == ["disconnect_storm"]


def test_disconnect_events_outside_the_window_do_not_abort(tmp_path):
    r = _storm_rig(tmp_path)
    r.run_for(100)
    for i in (1, 2, 3):
        _disconnect(r, i)
        r.clock.advance(200)  # 200 s apart: only 2 inside any 300 s window
    r.beat()
    r.orch.tick()
    assert r.orch.aborted is None


def test_two_disconnects_are_not_a_storm(tmp_path):
    r = _storm_rig(tmp_path)
    r.run_for(100)
    _disconnect(r, 1)
    r.clock.advance(5)
    _disconnect(r, 2)
    assert r.orch.aborted is None


def test_same_counter_value_is_counted_once(tmp_path):
    r = _storm_rig(tmp_path)
    r.run_for(100)
    for _ in range(10):
        r.clock.advance(5)
        r.beat([2, 3])
        r.beat([1], counters={"disconnected": 1})
        r.orch.tick()
    assert r.orch.aborted is None


def test_halt_rate_aborts_when_exceeded(tmp_path):
    r = Rig(tmp_path, n=3, mp=3, stagger=30,
            abort=dict(min_free_ram_mb=1500, halt_rate_per_h=2,
                       disconnect_storm=dict(n=50, window_s=300)))
    r.run_for(100)
    r.popen.last(1).exit(1)
    r.popen.last(2).exit(1)
    r.step(1)
    assert r.orch.aborted is None  # 2 halts == the limit, not more than it
    r.popen.last(3).exit(1)
    r.step(1)
    assert r.orch.aborted == "halt_rate"
    assert r.alerts == ["halt_rate"]
    assert {r.states[i] for i in (1, 2, 3)} == {"needs_human"}


def test_old_halts_do_not_count_towards_the_rate(tmp_path):
    r = Rig(tmp_path, n=3, mp=3, stagger=30,
            abort=dict(min_free_ram_mb=1500, halt_rate_per_h=2,
                       disconnect_storm=dict(n=50, window_s=300)))
    r.run_for(100)
    r.popen.last(1).exit(1)
    r.popen.last(2).exit(1)
    r.step(1)
    r.run_for(3700, step=20)
    r.popen.last(3).exit(1)
    r.step(1)
    assert r.orch.aborted is None


def test_abort_text_is_fixed_and_has_no_paths():
    for kind, text in ABORT_TEXT.items():
        assert "/" not in text and "\\" not in text and kind in ("low_ram", "disconnect_storm",
                                                                 "halt_rate")


def test_default_alert_writes_a_fixed_line_to_alerts_log(tmp_path):
    cfg = make_cfg(tmp_path, instances=[1], count=1)
    clock = FakeClock()
    orch = FleetOrchestrator(cfg, popen=FakePopen(), clock=clock, sleep=clock.sleep,
                             wall=clock.wall, free_ram=lambda: 10, manager=None, python="py")
    orch.tick()
    text = (cfg.paths.fleet_dir / "alerts.log").read_text(encoding="utf-8")
    assert ABORT_TEXT["low_ram"] in text and str(tmp_path) not in text


# ---- stop requests ---------------------------------------------------------------------------------

def test_fleet_stop_file_stops_everything(tmp_path):
    r = Rig(tmp_path, n=2, mp=2, stagger=30)
    r.run_for(100)
    r.cfg.paths.fleet_stop.write_text("stop")
    r.step(1)
    assert all(r.cfg.paths.stop_file(i).exists() for i in (1, 2))
    assert r.alerts == []  # a user stop is not an alarm
    for i in (1, 2):
        r.popen.last(i).exit(0)
    r.step(1)
    assert set(r.states.values()) == {"stopped"}


def test_stale_fleet_stop_file_is_cleared_at_startup(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.cfg.paths.fleet_dir.mkdir(parents=True, exist_ok=True)
    r.cfg.paths.fleet_stop.write_text("stop")
    r.orch.tick()
    assert not r.cfg.paths.fleet_stop.exists()
    assert len(r.popen.procs) == 1


def test_request_stop_marks_queued_as_stopped(tmp_path):
    r = Rig(tmp_path, n=4, mp=1)
    r.step(0)
    r.orch.request_stop()
    assert r.states[2] == r.states[3] == r.states[4] == "stopped"
    assert r.states[1] == "stopping"


def test_run_loop_until_all_terminal(tmp_path):
    r = Rig(tmp_path, n=2, mp=2, stagger=30)

    def sleep(s):
        r.clock.sleep(s)
        r.beat()
        for p in r.popen.procs:
            i = r.popen.index_of(p)
            if r.cfg.paths.stop_file(i).exists() and p.returncode is None:
                p.exit(0)

    r.orch = FleetOrchestrator(r.cfg, popen=r.popen, clock=r.clock, sleep=sleep, wall=r.clock.wall,
                               free_ram=lambda: 8000, manager=None, alert=r.alerts.append,
                               python="py")
    calls = {"n": 0}

    def should_stop():
        calls["n"] += 1
        return calls["n"] > 60

    code = r.orch.run(should_stop=should_stop)
    assert code == 0
    assert set(r.states.values()) == {"stopped"}


def test_run_returns_1_when_aborted(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, ram=lambda: 1)

    def sleep(s):
        r.clock.sleep(s)

    r.orch = FleetOrchestrator(r.cfg, popen=r.popen, clock=r.clock, sleep=sleep, wall=r.clock.wall,
                               free_ram=lambda: 1, manager=None, alert=r.alerts.append,
                               python="py")
    assert r.orch.run(should_stop=lambda: False) == 1


# ---- manager integration --------------------------------------------------------------------------------

def test_boot_then_bot_start(tmp_path):
    mgr = FakeManager(boot_after=1)
    r = Rig(tmp_path, n=1, mp=1, manager=mgr)
    r.orch.tick()
    assert ("launch", 1) in mgr.calls and r.states[1] == "booting"
    assert r.popen.procs == []
    r.step(5)
    assert r.popen.procs == []
    r.step(5)
    assert len(r.popen.procs) == 1 and r.states[1] == "running"


def test_already_running_emulator_is_not_launched_again(tmp_path):
    mgr = FakeManager()
    mgr.running.add(1)
    r = Rig(tmp_path, n=1, mp=1, manager=mgr)
    r.orch.tick()
    assert ("launch", 1) not in mgr.calls


def test_boot_timeout_goes_to_backoff(tmp_path):
    mgr = FakeManager(boot_after=10 ** 9)
    r = Rig(tmp_path, n=1, mp=1, manager=mgr, boot_timeout_s=120)
    r.orch.tick()
    r.run_for(130, step=5, beat=False)
    assert r.states[1] == "backoff" and r.popen.procs == []


def test_launch_failure_goes_to_backoff_not_crash(tmp_path):
    mgr = FakeManager(fail_launch=True)
    r = Rig(tmp_path, n=1, mp=1, manager=mgr)
    r.orch.tick()
    assert r.states[1] == "backoff"


# ---- fleet_status.json ---------------------------------------------------------------------------------

def _status(r):
    return json.loads(r.cfg.paths.fleet_status.read_text(encoding="utf-8"))


def test_fleet_status_content(tmp_path):
    r = Rig(tmp_path, n=2, mp=2, stagger=30)
    r.step(0)
    r.run_for(40, beat=False)
    r.beat([1], exp=321, last_alert={"kind": "stalled", "at": "x"})
    r.beat([2], exp=None)
    r.orch.tick()
    st = _status(r)
    rows = {x["index"]: x for x in st["instances"]}
    assert set(rows) == {1, 2}
    assert set(rows[1]) == {"index", "state", "exp_per_min", "uptime_s", "restarts", "last_alert"}
    assert rows[1]["state"] == "running" and rows[1]["exp_per_min"] == 321
    assert rows[1]["last_alert"] == "stalled" and rows[2]["exp_per_min"] is None
    assert rows[1]["uptime_s"] >= 40 and rows[1]["restarts"] == 0
    assert st["machine_id"] == "pc1" and st["aborted"] is None


def test_fleet_status_has_no_paths(tmp_path):
    r = Rig(tmp_path, n=2, mp=2)
    r.run_for(100)
    text = r.cfg.paths.fleet_status.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "runtime" not in text and ".yaml" not in text
    assert "/" not in text.replace("\\/", "")  # no slash at all: only counts, names, enums


def test_fleet_status_ignores_bogus_last_alert_kind(tmp_path):
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.beat([1], last_alert={"kind": "/etc/passwd", "at": "x"})
    r.orch.tick()
    assert _status(r)["instances"][0]["last_alert"] is None


def test_fleet_status_written_atomically(tmp_path, monkeypatch):
    import bot.fleet.orchestrator as mod
    seen = []
    real = os.replace

    def spy(src, dst):
        if str(dst).endswith("fleet_status.json"):
            seen.append((str(src), str(dst)))
        json.loads(Path(src).read_text(encoding="utf-8"))  # complete before it is swapped in
        real(src, dst)

    monkeypatch.setattr(mod.os, "replace", spy)
    r = Rig(tmp_path, n=1, mp=1)
    r.run_for(30)
    assert seen and all(s.endswith(".tmp") and d.endswith("fleet_status.json") for s, d in seen)
    assert not list(r.cfg.paths.fleet_dir.glob("*.tmp"))


def test_fleet_status_aborted_field_and_halt_state(tmp_path):
    r = Rig(tmp_path, n=1, mp=1, ram=lambda: 1)
    r.orch.tick()
    assert _status(r)["aborted"] == "low_ram"


# ---- never touches an index that is not allowed ------------------------------------------------------

@pytest.mark.parametrize("i", [0, -1, 5, 99])
def test_start_of_unlisted_index_refused(tmp_path, i):
    r = Rig(tmp_path, n=2, mp=2)
    with pytest.raises(FleetError) as e:
        r.orch.start_instance(i)
    assert e.value.kind == "not_allowed"
    assert r.popen.procs == []


def test_random_events_never_start_a_foreign_index(tmp_path):
    rng = random.Random(99)
    mgr = FakeManager()
    r = Rig(tmp_path, n=4, mp=3, stagger=30, manager=mgr)
    for _ in range(600):
        r.step(rng.choice([1, 5, 30, 70]))
        live = [p for p in r.popen.procs if p.returncode is None]
        if live and rng.random() < 0.3:
            rng.choice(live).exit(rng.choice([0, 1, 2, 3, -9]))
    for p in r.popen.procs:
        assert r.popen.index_of(p) in (1, 2, 3, 4)
        assert "runtime/fleet/0/" not in " ".join(p.argv)
    assert all(c[1] in (1, 2, 3, 4) for c in mgr.calls if c[0] in ("launch", "quit"))
    assert ("launch", 0) not in mgr.calls


def test_a_manual_start_clears_the_previous_runs_last_alert(tmp_path):
    # the panel showed "halt" for a run that had just been started again by hand (2026-12-04)
    r = Rig(tmp_path, n=1, mp=1)
    r.step(0)
    r.popen.last(1).exit(1)
    r.orch.tick()
    assert r.orch.last_alert(1) == "halt" and r.states[1] == "needs_human"
    assert r.orch.request_start(1, "quest") is True
    assert r.orch.last_alert(1) is None
