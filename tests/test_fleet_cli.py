"""Fleet CLI (python -m bot.fleet ...) with a fake manager: exit codes 0 ok, 1 error, 3 config."""
import json

import pytest
import yaml

from bot.fleet.cli import main
from bot.fleet.errors import FleetError
from bot.fleet.instance_cfg import load_fleet_config
from bot.fleet.manager import Instance
from bot.fleet.proc import CommandTimeout, RunResult
from bot.fleet.ram import read_free_ram_mb
from tests.test_fleet_common import FakeManager, fleet_dict, make_cfg, write_fleet


def run(tmp_path, argv, manager=None, **kw):
    cfgp = tmp_path / "fleet.yaml"
    if not cfgp.exists():
        write_fleet(tmp_path)

    def factory(cfg):
        if manager is None:
            raise AssertionError("manager must not be built for this command")
        return manager

    return main(["--config", str(cfgp), *argv], manager_factory=factory, repo_root=tmp_path, **kw)


# ---- config errors -> 3 ---------------------------------------------------------------------

@pytest.mark.parametrize("cmd", ["list", "create 1", "calibrate", "run", "stop", "status"])
def test_missing_config_is_exit_3(tmp_path, cmd):
    code = main(["--config", str(tmp_path / "nope.yaml"), *cmd.split()],
                manager_factory=lambda c: FakeManager(), repo_root=tmp_path)
    assert code == 3


@pytest.mark.parametrize("cmd", ["list", "create 1", "calibrate", "run", "stop", "status"])
def test_instance_zero_in_config_is_exit_3(tmp_path, cmd):
    write_fleet(tmp_path, instances=[0, 1], count=None)
    code = run(tmp_path, cmd.split(), manager=FakeManager())
    assert code == 3


def test_config_errors_do_not_print_paths(tmp_path, capsys):
    main(["--config", str(tmp_path / "nope.yaml"), "list"], manager_factory=lambda c: None,
         repo_root=tmp_path)
    out = capsys.readouterr()
    assert str(tmp_path) not in out.out + out.err


def test_no_subcommand_or_bad_usage_is_exit_1(tmp_path):
    write_fleet(tmp_path)
    assert run(tmp_path, [], manager=FakeManager()) == 1
    assert run(tmp_path, ["create", "x"], manager=FakeManager()) == 1
    assert run(tmp_path, ["frobnicate"], manager=FakeManager()) == 1


# ---- list -----------------------------------------------------------------------------------------

def test_list_marks_protected_and_fleet_instances(tmp_path, capsys):
    mgr = FakeManager(instances=[Instance(0, "main", False, -1, 1600, 900, 240),
                                 Instance(1, "yg1", False, -1, 1600, 900, 240),
                                 Instance(7, "other", False, -1, 1600, 900, 240)])
    assert run(tmp_path, ["list"], manager=mgr) == 0
    rows = {ln.split()[0]: ln for ln in capsys.readouterr().out.splitlines() if ln[:1].isdigit()}
    assert "protected" in rows["0"] and "fleet" in rows["1"]
    assert "protected" not in rows["7"] and "fleet" not in rows["7"]


def test_list_manager_error_is_exit_1(tmp_path):
    class Boom(FakeManager):
        def list(self):
            raise FleetError("ldconsole_timeout")

    assert run(tmp_path, ["list"], manager=Boom()) == 1


# ---- create ------------------------------------------------------------------------------------------

def test_create_clones_from_template_and_applies_settings(tmp_path):
    mgr = FakeManager()
    assert run(tmp_path, ["create", "1"], manager=mgr) == 0
    assert ("copy", "yg1", 0) in mgr.calls
    assert ("modify", 1, 2, 2048, (1600, 900, 240)) in mgr.calls
    bot_yaml = tmp_path / "runtime" / "fleet" / "1" / "bot.yaml"
    assert yaml.safe_load(bot_yaml.read_text())["ldplayer_index"] == 1


@pytest.mark.parametrize("n", ["0", "5", "-1", "99"])
def test_create_refuses_index_zero_and_unlisted(tmp_path, n):
    mgr = FakeManager()
    assert run(tmp_path, ["create", n], manager=mgr) == 1
    assert not [c for c in mgr.calls if c[0] in ("copy", "add", "modify")]


def test_create_refuses_zero_even_if_manager_would_allow(tmp_path):
    mgr = FakeManager()
    run(tmp_path, ["create", "0"], manager=mgr)
    assert mgr.calls == []  # not even a list call: refused up front


def test_create_existing_instance_is_idempotent(tmp_path):
    mgr = FakeManager()
    assert run(tmp_path, ["create", "1"], manager=mgr) == 0
    n = len(mgr.calls)
    assert run(tmp_path, ["create", "1"], manager=mgr) == 0
    assert not [c for c in mgr.calls[n:] if c[0] in ("copy", "modify")]


def test_create_out_of_order_is_refused(tmp_path):
    mgr = FakeManager()
    assert run(tmp_path, ["create", "3"], manager=mgr) == 1  # next free index is 1, not 3
    assert not [c for c in mgr.calls if c[0] == "copy"]


def test_create_missing_template_is_exit_1(tmp_path):
    write_fleet(tmp_path, template=4)
    mgr = FakeManager()
    assert run(tmp_path, ["create", "1"], manager=mgr) == 1
    assert not [c for c in mgr.calls if c[0] == "copy"]


def test_create_manager_failure_is_exit_1(tmp_path, capsys):
    class Boom(FakeManager):
        def copy(self, name, src):
            raise FleetError("ldconsole_failed")

    assert run(tmp_path, ["create", "1"], manager=Boom()) == 1
    assert str(tmp_path) not in capsys.readouterr().err


# ---- stop / status -------------------------------------------------------------------------------------

def test_stop_writes_stop_files_without_touching_the_manager(tmp_path):
    assert run(tmp_path, ["stop"]) == 0
    cfg = load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)
    assert cfg.paths.fleet_stop.exists()
    for i in cfg.instances:
        assert cfg.paths.stop_file(i).exists()
    assert not (tmp_path / "runtime" / "fleet" / "0").exists()


def test_status_not_running(tmp_path, capsys):
    assert run(tmp_path, ["status"]) == 0
    assert "not running" in capsys.readouterr().out.lower()


def test_status_prints_instances(tmp_path, capsys):
    cfg = make_cfg(tmp_path)
    cfg.paths.fleet_dir.mkdir(parents=True)
    import time
    now = time.time()
    cfg.paths.fleet_status.write_text(json.dumps({
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "machine_id": "pc1", "aborted": None,
        "instances": [{"index": 1, "state": "running", "exp_per_min": 321, "uptime_s": 99,
                       "restarts": 2, "last_alert": "stalled"}]}), encoding="utf-8")
    assert run(tmp_path, ["status"]) == 0
    out = capsys.readouterr().out
    assert "running" in out and "321" in out and "stalled" in out and "STALE" not in out


def test_status_marks_stale_file(tmp_path, capsys):
    cfg = make_cfg(tmp_path)
    cfg.paths.fleet_dir.mkdir(parents=True)
    cfg.paths.fleet_status.write_text(json.dumps({
        "updated_at": "2020-01-01T00:00:00", "machine_id": "pc1", "aborted": None,
        "instances": []}), encoding="utf-8")
    assert run(tmp_path, ["status"]) == 0
    assert "STALE" in capsys.readouterr().out


def test_status_corrupt_file_is_not_a_crash(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.paths.fleet_dir.mkdir(parents=True)
    cfg.paths.fleet_status.write_text("{nope")
    assert run(tmp_path, ["status"]) == 0


# ---- run -------------------------------------------------------------------------------------------------

class FakeOrch:
    def __init__(self, code=0):
        self.code = code
        self.ran = False

    def run(self, should_stop=None):
        self.ran = True
        return self.code


def test_run_returns_orchestrator_code_and_releases_lock(tmp_path):
    orch = FakeOrch(0)
    assert run(tmp_path, ["run"], manager=FakeManager(), orchestrator_factory=lambda c, m: orch) == 0
    assert orch.ran
    cfg = load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)
    assert not cfg.paths.lock.exists()


def test_run_aborted_fleet_is_exit_1(tmp_path):
    assert run(tmp_path, ["run"], manager=FakeManager(),
               orchestrator_factory=lambda c, m: FakeOrch(1)) == 1


def test_run_refuses_a_second_orchestrator(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.paths.fleet_dir.mkdir(parents=True)
    cfg.paths.lock.write_text("4242")
    orch = FakeOrch()
    code = run(tmp_path, ["run"], manager=FakeManager(), orchestrator_factory=lambda c, m: orch,
               pid_alive=lambda pid: pid == 4242)
    assert code == 1 and not orch.ran
    assert cfg.paths.lock.exists()  # someone else's lock is left alone


def test_run_takes_over_a_stale_lock(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.paths.fleet_dir.mkdir(parents=True)
    cfg.paths.lock.write_text("4242")
    orch = FakeOrch()
    code = run(tmp_path, ["run"], manager=FakeManager(), orchestrator_factory=lambda c, m: orch,
               pid_alive=lambda pid: False)
    assert code == 0 and orch.ran


def test_run_unexpected_error_releases_lock_and_is_exit_1(tmp_path):
    class Boom:
        def run(self, should_stop=None):
            raise FleetError("ldconsole_failed")

    assert run(tmp_path, ["run"], manager=FakeManager(),
               orchestrator_factory=lambda c, m: Boom()) == 1
    cfg = load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)
    assert not cfg.paths.lock.exists()


# ---- calibrate -------------------------------------------------------------------------------------------

def test_calibrate_records_ram_deltas(tmp_path):
    levels = iter([8000, 6000, 4100, 2000])
    mgr = FakeManager()
    code = run(tmp_path, ["calibrate"], manager=mgr, free_ram=lambda: next(levels),
               sleep=lambda s: None)
    assert code == 0
    cal = json.loads((tmp_path / "runtime" / "fleet" / "calibration.json").read_text())
    assert cal["per_instance_mb"] == 2000
    assert cal["max_parallel"] == 3  # (8000 - 1500) // 2000
    assert [m["n"] for m in cal["measurements"]] == [1, 2, 3]
    launches = [c[1] for c in mgr.calls if c[0] == "launch"]
    assert launches == [1, 2, 3]
    assert {c[1] for c in mgr.calls if c[0] == "quit"} == {1, 2, 3}  # cleaned up afterwards
    cfg = load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)
    assert load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path).resolve_max_parallel() == 2
    write_fleet(tmp_path, max_parallel="auto")
    assert load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path).resolve_max_parallel() == 3
    assert cfg.instances == (1, 2, 3, 4)


def test_calibrate_only_uses_listed_instances(tmp_path):
    write_fleet(tmp_path, instances=[5, 6], count=2)
    levels = iter([8000, 6000, 4000])
    mgr = FakeManager()
    assert run(tmp_path, ["calibrate"], manager=mgr, free_ram=lambda: next(levels),
               sleep=lambda s: None) == 0
    assert [c[1] for c in mgr.calls if c[0] == "launch"] == [5, 6]


def test_calibrate_without_ram_reader_is_exit_1(tmp_path):
    mgr = FakeManager()
    assert run(tmp_path, ["calibrate"], manager=mgr, free_ram=lambda: None,
               sleep=lambda s: None) == 1
    assert not (tmp_path / "runtime" / "fleet" / "calibration.json").exists()
    assert not [c for c in mgr.calls if c[0] == "launch"]


def test_calibrate_refuses_when_a_fleet_instance_is_already_running(tmp_path):
    mgr = FakeManager(instances=[Instance(0, "main", False, -1, 1600, 900, 240),
                                 Instance(1, "yg1", True, 99, 1600, 900, 240)])
    mgr.running.add(1)
    assert run(tmp_path, ["calibrate"], manager=mgr, free_ram=lambda: 8000,
               sleep=lambda s: None) == 1
    assert not [c for c in mgr.calls if c[0] == "launch"]


def test_calibrate_failure_still_quits_what_it_launched(tmp_path):
    class Boom(FakeManager):
        def wait_boot(self, idx, timeout):
            if idx == 2:
                raise FleetError("boot_timeout")

    mgr = Boom()
    assert run(tmp_path, ["calibrate"], manager=mgr, free_ram=lambda: 8000,
               sleep=lambda s: None) == 1
    assert {c[1] for c in mgr.calls if c[0] == "quit"} == {1, 2}


# ---- free RAM reader --------------------------------------------------------------------------------------

def test_free_ram_reads_kb_via_argv_list_with_timeout():
    seen = []

    def runner(argv, timeout):
        seen.append((argv, timeout))
        return RunResult(0, b"4096000\r\n", b"")

    assert read_free_ram_mb(runner) == 4000
    argv, timeout = seen[0]
    assert isinstance(argv, list) and "Win32_OperatingSystem" in " ".join(argv)
    assert "FreePhysicalMemory" in " ".join(argv) and timeout > 0
    assert "-NoProfile" in argv


@pytest.mark.parametrize("res", [RunResult(1, b"", b"x"), RunResult(0, b"", b""),
                                 RunResult(0, b"garbage", b""), RunResult(0, b"-5", b"")])
def test_free_ram_failure_returns_none(res):
    assert read_free_ram_mb(lambda a, t: res) is None


@pytest.mark.parametrize("exc", [CommandTimeout("x"), FleetError("exe_missing"), OSError("x"),
                                 RuntimeError("x")])
def test_free_ram_exception_returns_none(exc):
    def runner(a, t):
        raise exc

    assert read_free_ram_mb(runner) is None
