"""Command line of the fleet:  python -m bot.fleet [--config FILE] list | create N | calibrate | run | stop | status

Exit codes: 0 ok, 1 error (a refused or failed operation), 3 config error.
Instance 0 (the main account) and any index that is not in the config's `instances` list are refused.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from bot.fleet.calibrate import calibrate
from bot.fleet.errors import FleetConfigError, FleetError
from bot.fleet.instance_cfg import FleetConfig, load_fleet_config
from bot.fleet.manager import InstanceManager
from bot.fleet.orchestrator import FleetOrchestrator
from bot.fleet.proc import default_runner
from bot.fleet.profile import PROFILE_KEYS, resolve_profile, validate_profile
from bot.fleet.ram import read_free_ram_mb

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = "configs/fleet.local.yaml"
EXIT_OK, EXIT_ERROR, EXIT_CONFIG = 0, 1, 3
STATUS_STALE_S = 60.0


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _default_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m bot.fleet")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show the LDPlayer instances")
    c = sub.add_parser("create", help="clone instance N from the template")
    c.add_argument("index", type=int)
    c.add_argument("--class", dest="char_class", default=None, help="sword|ninja|spear|harp|saber|healer|archer|random")
    c.add_argument("--gender", dest="char_gender", default=None, help="male|female|random")
    c.add_argument("--faction", dest="faction", default=None, help="none|good|evil|fate (default none: the user picks by hand)")
    c.add_argument("--name", dest="char_name", default=None, help="character name or random")
    sub.add_parser("calibrate", help="measure RAM per instance (starts emulators!)")
    sub.add_parser("run", help="run the fleet until stopped")
    sub.add_parser("stop", help="ask a running fleet to stop (stop files)")
    sub.add_parser("status", help="show runtime/fleet/fleet_status.json")
    return ap


def main(argv=None, *, manager_factory=None, orchestrator_factory=None, free_ram=None,
         repo_root=None, sleep=time.sleep, pid_alive=None) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as e:
        return EXIT_OK if e.code in (0, None) else EXIT_ERROR
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = root / cfg_path
    try:
        cfg = load_fleet_config(cfg_path, repo_root=root)
    except FleetConfigError as e:
        _err(f"CONFIG ERROR: {e}")
        return EXIT_CONFIG

    def make_manager():
        if manager_factory is not None:
            return manager_factory(cfg)
        return InstanceManager(default_runner, cfg.ldconsole_path, cfg.adb_path,
                               allowed=cfg.instances)

    try:
        if args.cmd == "list":
            return _list(cfg, make_manager())
        if args.cmd == "create":
            cli = {k: getattr(args, k) for k in PROFILE_KEYS if getattr(args, k) is not None}
            return _create(cfg, args.index, make_manager, cli)
        if args.cmd == "stop":
            return _stop(cfg)
        if args.cmd == "status":
            return _status(cfg)
        if args.cmd == "calibrate":
            return _calibrate(cfg, make_manager(), free_ram or read_free_ram_mb, sleep)
        if args.cmd == "run":
            return _run(cfg, make_manager, orchestrator_factory, free_ram or read_free_ram_mb,
                        pid_alive or _default_pid_alive)
    except FleetError as e:
        _err(f"FLEET ERROR: {e}")
        return EXIT_ERROR
    return EXIT_ERROR


# ---- commands --------------------------------------------------------------------------------------

def _list(cfg: FleetConfig, mgr) -> int:
    print("idx  name                 state    size        role")
    for i in mgr.list():
        role = "protected (main account)" if i.index == 0 else (
            "fleet" if cfg.is_allowed(i.index) else "-")
        print(f"{i.index:<4} {i.name:<20} {'running' if i.running else 'stopped':<8} "
              f"{i.width}x{i.height:<6} {role}")
    return EXIT_OK


def _create(cfg: FleetConfig, n: int, make_manager, cli: dict) -> int:
    if not cfg.is_allowed(n):  # index 0, or not in `instances`: refused before anything runs
        _err(f"REFUSED: instance {n} is not in the fleet's instances list "
             "(index 0 is the main account and is never touched)")
        return EXIT_ERROR
    try:
        cli = validate_profile(cli, "options")
    except FleetConfigError as e:
        _err(f"REFUSED: {e}")
        return EXIT_ERROR
    mgr = make_manager()
    existing = {i.index: i for i in mgr.list()}
    if n in existing:
        resolve_profile(cfg, n, cli)  # refuses options that contradict the stored profile
        cfg.render(n)
        print(f"instance {n} already exists; bot config refreshed")
        return EXIT_OK
    if cfg.template not in existing:
        _err("template instance not found in ldconsole")
        return EXIT_ERROR
    nxt = max(existing) + 1
    if n != nxt:
        _err(f"instances are numbered in creation order: the next free index is {nxt}, not {n}")
        return EXIT_ERROR
    name = cfg.name_for(n)
    prof = resolve_profile(cfg, n, cli)  # chosen here, once; refused before anything is cloned
    mgr.copy(name, cfg.template)
    if not any(i.index == n and i.name == name for i in mgr.list()):
        raise FleetError("create_failed")
    mgr.modify(n, cfg.cpu, cfg.memory_mb, cfg.resolution)
    cfg.render(n)
    print(f"instance {n} created from template {cfg.template}; profile: class={prof['char_class']} "
          f"gender={prof['char_gender']} name={prof['char_name']} faction={prof['faction']}")
    return EXIT_OK


def _stop(cfg: FleetConfig) -> int:
    paths = cfg.paths
    paths.fleet_dir.mkdir(parents=True, exist_ok=True)
    paths.fleet_stop.write_text("stop", encoding="utf-8")
    for i in cfg.instances:
        p = cfg.stop_path(i)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("stop", encoding="utf-8")
    print("stop requested for the fleet")
    return EXIT_OK


def _status(cfg: FleetConfig) -> int:
    try:
        data = json.loads(cfg.paths.fleet_status.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        print("fleet is not running (no status file)")
        return EXIT_OK
    stale = ""
    try:
        age = time.time() - datetime.fromisoformat(str(data.get("updated_at"))).timestamp()
        if age > STATUS_STALE_S:
            stale = "  STALE (the orchestrator is probably not running)"
    except ValueError:
        stale = "  STALE"
    print(f"machine {data.get('machine_id')}  updated {data.get('updated_at')}{stale}")
    if data.get("aborted"):
        print(f"ABORTED: {data['aborted']}")
    for r in data.get("instances", []):
        print(f"  {r.get('index'):<3} {str(r.get('state')):<12} exp/min={r.get('exp_per_min')} "
              f"uptime={r.get('uptime_s')}s restarts={r.get('restarts')} "
              f"alert={r.get('last_alert')}")
    return EXIT_OK


def _calibrate(cfg: FleetConfig, mgr, free_ram, sleep) -> int:
    res = calibrate(cfg, mgr, free_ram, sleep)
    print(f"calibration done: about {res['per_instance_mb']} MB per instance, "
          f"max_parallel {res['max_parallel']}")
    return EXIT_OK


def _run(cfg: FleetConfig, make_manager, orchestrator_factory, free_ram, pid_alive) -> int:
    lock = cfg.paths.lock
    cfg.paths.fleet_dir.mkdir(parents=True, exist_ok=True)
    if lock.exists():
        try:
            pid = int(lock.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pid = -1
        if pid > 0 and pid_alive(pid):
            _err("another fleet orchestrator is already running; use 'stop' first")
            return EXIT_ERROR
    lock.write_text(str(os.getpid()), encoding="utf-8")
    stop = threading.Event()
    restore = _install_signals(stop)
    try:
        mgr = make_manager()
        orch = (orchestrator_factory(cfg, mgr) if orchestrator_factory is not None
                else FleetOrchestrator(cfg, manager=mgr, free_ram=free_ram))
        code = orch.run(should_stop=stop.is_set)
        print("fleet finished" if code == 0 else "fleet finished with errors or an abort")
        return code
    finally:
        restore()
        try:
            lock.unlink()
        except OSError:
            pass


def _install_signals(stop: threading.Event):
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    old = {}
    for name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, name, None)
        if sig is not None:
            old[sig] = signal.signal(sig, lambda *_: stop.set())

    def restore():
        for sig, handler in old.items():
            signal.signal(sig, handler)

    return restore
