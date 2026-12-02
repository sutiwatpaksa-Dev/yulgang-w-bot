"""Shared fakes for the fleet tests (no test functions here). Nothing in the fleet tests may touch a
real LDPlayer, adb, PowerShell or subprocess: everything goes through these fakes."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import yaml

LD = "/fake/ld/ldconsole.exe"
ADB = "/fake/ld/adb.exe"
BASE_BOT = "ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'\nmode: quest\nnotify_status_interval_s: 10\n"

LIST2_SAMPLE = (
    "0,LDPlayer,0,0,0,-1,-1,1600,900,240\r\n"
    "1,pilot1,0,0,1,1234,5678,1600,900,240\r\n"
)


class FakeClock:
    """Monotonic clock whose sleep() advances time; wall() follows the same timeline."""

    def __init__(self, start: float = 1000.0, wall0: float = 1_700_000_000.0):
        self.now = start
        self._start = start
        self._wall0 = wall0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.now += s

    def advance(self, s: float) -> None:
        self.now += s

    def wall(self) -> float:
        return self._wall0 + (self.now - self._start)

    def stamp(self, ago: float = 0.0) -> str:
        return datetime.fromtimestamp(self.wall() - ago).isoformat(timespec="seconds")


class FakeRunner:
    """Records every argv; `handler(argv, timeout)` returns a RunResult or raises."""

    def __init__(self, handler=None):
        from bot.fleet.proc import RunResult
        self.calls: list[tuple[list, float]] = []
        self._rr = RunResult
        self.handler = handler or (lambda argv, timeout: self._rr(0, b"", b""))

    def __call__(self, argv, timeout):
        self.calls.append((argv, timeout))
        return self.handler(argv, timeout)

    def ok(self, out: str = "", rc: int = 0, err: str = ""):
        return self._rr(rc, out.encode(), err.encode())


class FakeProc:
    def __init__(self, argv, cwd=None):
        self.argv = list(argv)
        self.cwd = cwd
        self.returncode = None
        self.killed = False
        self.terminated = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        if self.returncode is None:
            self.returncode = -9

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return self.returncode

    def exit(self, code: int):
        self.returncode = code


class FakePopen:
    """The injected Popen factory: keeps every process it created."""

    def __init__(self):
        self.procs: list[FakeProc] = []

    def __call__(self, argv, cwd=None):
        p = FakeProc(argv, cwd)
        self.procs.append(p)
        return p

    def index_of(self, proc: FakeProc) -> int:
        a = proc.argv
        cfg = a[a.index("--config") + 1]
        return int(cfg.split("/")[-2])

    def for_index(self, i: int) -> list[FakeProc]:
        return [p for p in self.procs if self.index_of(p) == i]

    def last(self, i: int) -> FakeProc:
        return self.for_index(i)[-1]


class FakeManager:
    """Stands in for InstanceManager inside the orchestrator and the CLI."""

    def __init__(self, instances=None, boot_after: int = 0, fail_launch=False):
        from bot.fleet.manager import Instance
        self._I = Instance
        self.instances = list(instances if instances is not None else [
            Instance(0, "LDPlayer", False, -1, 1600, 900, 240)])
        self.calls: list[tuple] = []
        self.boot_after = boot_after
        self._probes: dict[int, int] = {}
        self.fail_launch = fail_launch
        self.running: set[int] = set()

    def list(self):
        self.calls.append(("list",))
        return [self._I(i.index, i.name, i.index in self.running, i.pid, i.width, i.height, i.dpi)
                for i in self.instances]

    def copy(self, name, src):
        self.calls.append(("copy", name, src))
        idx = max(i.index for i in self.instances) + 1
        self.instances.append(self._I(idx, name, False, -1, 1600, 900, 240))

    def add(self, name):
        self.calls.append(("add", name))

    def modify(self, idx, cpu, memory, resolution):
        self.calls.append(("modify", idx, cpu, memory, tuple(resolution)))

    def launch(self, idx):
        self.calls.append(("launch", idx))
        if self.fail_launch:
            from bot.fleet.errors import FleetError
            raise FleetError("ldconsole_failed")
        self.running.add(idx)

    def quit(self, idx):
        self.calls.append(("quit", idx))
        self.running.discard(idx)

    def is_running(self, idx):
        return idx in self.running

    def boot_ready(self, idx):
        n = self._probes.get(idx, 0) + 1
        self._probes[idx] = n
        return n > self.boot_after

    def wait_boot(self, idx, timeout):
        self.calls.append(("wait_boot", idx))

    def start_game(self, idx, package):
        self.calls.append(("start_game", idx))

    def serial(self, idx):
        return f"127.0.0.1:{5555 + 2 * idx}"


def fleet_dict(**over) -> dict:
    d = dict(machine_id="pc1", instances=[1, 2, 3, 4], count=4, template=0, name_prefix="yg",
             cpu=2, memory_mb=2048, resolution=[1600, 900, 240], max_parallel=2, stagger_s=60,
             base_bot_config="config/base.yaml",
             abort=dict(min_free_ram_mb=1500, halt_rate_per_h=6,
                        disconnect_storm=dict(n=3, window_s=300)))
    d.update(over)
    return {k: v for k, v in d.items() if v is not None}


def write_fleet(root: Path, **over) -> Path:
    (root / "config").mkdir(parents=True, exist_ok=True)
    base = root / "config" / "base.yaml"
    if not base.exists():
        base.write_text(BASE_BOT, encoding="utf-8")
    p = root / "fleet.yaml"
    p.write_text(yaml.safe_dump(fleet_dict(**over)), encoding="utf-8")
    return p


def make_cfg(root: Path, **over):
    from bot.fleet.instance_cfg import load_fleet_config
    return load_fleet_config(write_fleet(root, **over), repo_root=root)


def write_instance_status(cfg, i: int, clock: FakeClock, *, ago: float = 0.0, exp=None,
                          counters=None, last_alert=None, exit_code=None):
    d = cfg.paths.instance_dir(i)
    d.mkdir(parents=True, exist_ok=True)
    data = {"updated_at": clock.stamp(ago), "state": "FARMING", "online": True,
            "last_alert": last_alert, "counters": counters or {}, "exp_per_min": exp,
            "run_s": 5, "exit": exit_code}
    (d / "logs").mkdir(exist_ok=True)
    (d / "logs" / "status.json").write_text(json.dumps(data), encoding="utf-8")
