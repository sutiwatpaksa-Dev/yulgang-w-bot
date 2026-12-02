"""python -m bot.control serve | check, with a fake orchestrator and a real server on a free port."""
import http.client
import os
import signal
import socket

import pytest
import yaml

from bot.control import cli
from bot.control.config import OPT_IN_PHRASE
from bot.control.procscan import BotProc
from tests.test_control_common import FakeOrch
from tests.test_fleet_common import BASE_BOT, LIST2_SAMPLE, FakeRunner


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def write_cfg(root, port=None, indexes=(2,), **over):
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "bot.yaml").write_text(BASE_BOT, encoding="utf-8")
    d = {"machine_id": "pc1", "port": port or free_port(),
         "instances": [{"index": i, "label": f"i{i}", "bot_config": "config/bot.yaml"}
                       for i in indexes]}
    if 0 in indexes:
        d["main_account_opt_in"] = OPT_IN_PHRASE
    d.update(over)
    p = root / "control.yaml"
    p.write_text(yaml.safe_dump(d), encoding="utf-8")
    return p


def runner_fake(png=b"\x89PNG"):
    def handler(argv, timeout):
        if argv[1:] == ["list2"]:
            return r.ok(LIST2_SAMPLE.replace("1,pilot1,0,0,1", "2,fresh2,0,0,1"))
        if "screencap" in argv:
            return r.ok(png.decode("latin1"))
        raise AssertionError(f"unexpected command {argv}")
    r = FakeRunner(handler)
    return r


class Env:
    def __init__(self, tmp_path, **over):
        self.root = tmp_path
        self.cfg_path = write_cfg(tmp_path, **over)
        self.orch = FakeOrch((2,))
        self.runner = runner_fake()
        self.procs = []
        self.factory_args = None

    def factory(self, cfg, free_ram):
        self.factory_args = (cfg, free_ram)
        return self.orch

    def run(self, *argv, **kw):
        base = dict(repo_root=self.root, orchestrator_factory=self.factory, runner=self.runner,
                    scan=lambda: self.procs, free_ram=lambda: 5000,
                    encode=lambda png: b"JPG")
        base.update(kw)
        return cli.main(["--config", str(self.cfg_path), *argv], **base)

    @property
    def port(self):
        return yaml.safe_load(self.cfg_path.read_text())["port"]

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", path)
        r = c.getresponse()
        return r.status, r.read()


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_check_ok_and_no_orchestrator(env, capsys):
    assert env.run("check") == 0
    out = capsys.readouterr().out
    assert "pc1" in out and str(env.root) not in out
    assert env.factory_args is None


def test_config_errors_exit_3_without_paths(tmp_path, capsys):
    for cmd in ("check", "serve"):
        p = write_cfg(tmp_path, indexes=(0,), main_account_opt_in="nope")
        code = cli.main(["--config", str(p), cmd], repo_root=tmp_path)
        assert code == 3
    code = cli.main(["--config", str(tmp_path / "missing.yaml"), "serve"], repo_root=tmp_path)
    assert code == 3
    cap = capsys.readouterr()
    assert str(tmp_path) not in cap.out + cap.err


def test_usage_errors_exit_1(env):
    assert env.run() == 1
    assert env.run("frobnicate") == 1


def test_serve_runs_server_adopts_and_cleans_up(env, capsys):
    env.procs = [BotProc(7, "control", 2), BotProc(8, "control", 9), BotProc(9, "foreign")]
    seen = {}

    def hook(should_stop):
        seen["stop"] = should_stop()
        seen["lock"] = (env.root / "runtime/fleet/orchestrator.lock").read_text()
        seen["health"] = env.get("/healthz")
        seen["state"] = env.get("/api/state")
        seen["preview"] = env.get("/api/preview/2.jpg")

    env.orch.on_serve = hook
    assert env.run("serve") == 0
    assert seen["stop"] is False and seen["lock"] == str(os.getpid())
    assert seen["health"] == (200, b"ok")
    assert seen["state"][0] == 200
    assert seen["preview"] == (200, b"JPG")
    assert [i for i, _ in env.orch.adopted] == [2]  # only listed instances, only bot processes
    assert not (env.root / "runtime/fleet/orchestrator.lock").exists()
    assert f"http://127.0.0.1:{env.port}/" in capsys.readouterr().out
    argvs = [c[0] for c in env.runner.calls]
    shots = [a for a in argvs if "screencap" in a]
    assert shots == [[env.factory_args[0].adb_path, "-s", "127.0.0.1:5559", "exec-out", "screencap", "-p"]]
    with pytest.raises(OSError):  # the server is shut down
        env.get("/healthz")


def test_orchestrator_is_interactive_and_gets_cached_ram(env):
    env.run("serve")
    cfg, free_ram = env.factory_args
    assert cfg.active == (2,)
    assert free_ram() == 5000  # sampled once before the orchestrator starts


def test_signals_request_a_graceful_stop(env):
    seen = {}

    def hook(should_stop):
        seen["before"] = should_stop()
        signal.raise_signal(signal.SIGTERM)
        seen["after"] = should_stop()

    env.orch.on_serve = hook
    old = signal.getsignal(signal.SIGTERM)
    assert env.run("serve") == 0
    assert seen == {"before": False, "after": True}
    assert signal.getsignal(signal.SIGTERM) == old  # handlers are restored


def test_sighup_and_sigint_too(env):
    seen = []

    def hook(should_stop):
        for sig in (signal.SIGHUP, signal.SIGINT):
            cli_stop = should_stop()
            seen.append(cli_stop)
        signal.raise_signal(signal.SIGHUP)
        seen.append(should_stop())

    env.orch.on_serve = hook
    assert env.run("serve") == 0
    assert seen == [False, False, True]


def test_second_panel_is_refused_when_lock_is_held(env, capsys):
    lock = env.root / "runtime/fleet/orchestrator.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("4242")
    assert env.run("serve", pid_alive=lambda pid: pid == 4242) == 1
    assert env.orch.served is None
    assert lock.read_text() == "4242"  # not ours: left alone
    assert "already running" in capsys.readouterr().err


def test_stale_lock_is_taken_over(env):
    lock = env.root / "runtime/fleet/orchestrator.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("4242")
    assert env.run("serve", pid_alive=lambda pid: False) == 0
    assert env.orch.served is not None


def test_port_busy_is_exit_1_and_lock_released(env, capsys):
    s = socket.socket()
    s.bind(("127.0.0.1", env.port))
    s.listen(1)
    try:
        assert env.run("serve") == 1
    finally:
        s.close()
    assert env.orch.served is None
    assert not (env.root / "runtime/fleet/orchestrator.lock").exists()
    assert "port" in capsys.readouterr().err
