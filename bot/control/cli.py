"""python -m bot.control serve [--config FILE] | check

serve: the orchestrator in interactive mode + the local web panel, one process. It takes the same lock
as `bot.fleet run` (runtime/fleet/orchestrator.lock) so the two can never run together. SIGINT, SIGTERM
and SIGHUP (closing the console window) stop every bot gracefully. Bots that are already running
(found in /proc) are adopted.

Exit codes: 0 ok, 1 refused (lock held, port busy, usage), 3 config error.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
from pathlib import Path

from bot.control.config import ControlConfig, load_control_config
from bot.control.emu import devices_online, instance_online
from bot.control.preview import PreviewCache, default_encode, screencap_argv
from bot.control.procscan import AdoptedProc, _pid_alive, scan_proc
from bot.control.service import ControlService
from bot.control.web import make_server, new_token
from bot.fleet.errors import FleetConfigError
from bot.fleet.proc import default_runner
from bot.fleet.ram import read_free_ram_mb

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_CONFIG = "configs/control.local.yaml"
EXIT_OK, EXIT_ERROR, EXIT_CONFIG = 0, 1, 3
CAPTURE_TIMEOUT_S = 15.0


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m bot.control")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the control panel (starts no bot until you press Start)")
    sub.add_parser("check", help="validate the config only")
    return ap


def main(argv=None, *, repo_root=None, orchestrator_factory=None, runner=default_runner,
         scan=scan_proc, free_ram=None, pid_alive=_pid_alive, encode=default_encode) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as e:
        return EXIT_OK if e.code in (0, None) else EXIT_ERROR
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = root / cfg_path
    try:
        cfg = load_control_config(cfg_path, repo_root=root)
    except FleetConfigError as e:
        _err(f"CONFIG ERROR: {e}")
        return EXIT_CONFIG
    if args.cmd == "check":
        return _check(cfg)
    return _serve(cfg, orchestrator_factory, runner, scan, free_ram or read_free_ram_mb,
                  pid_alive, encode)


def _check(cfg: ControlConfig) -> int:
    print(f"config ok: machine {cfg.machine_id}, port {cfg.port}")
    for s in cfg.specs:
        main = "  (MAIN ACCOUNT, needs confirmation on every start)" if s.index == 0 else ""
        print(f"  instance {s.index} [{s.label}] modes {', '.join(s.modes)}{main}")
    return EXIT_OK


def _lock_owner(lock: Path) -> int:
    try:
        return int(lock.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return -1


def _install_signals(stop: threading.Event):
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    old = {}
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            old[sig] = signal.signal(sig, lambda *_: stop.set())

    def restore():
        for sig, handler in old.items():
            signal.signal(sig, handler)

    return restore


def _audit_sink(fleet_dir):
    """`panel-audit.jsonl` next to the fleet files: every command the panel received (who asked, what,
    and whether it was accepted, refused or rejected). Never the token. Best effort."""
    try:
        import time
        from bot.runlog import RunLog, new_run_id
        runlog = RunLog(fleet_dir / "panel-audit.jsonl", new_run_id(), time.monotonic, time.time)
        return lambda rec: runlog.event("command", **rec)
    except Exception:
        return None


def _serve(cfg, orchestrator_factory, runner, scan, free_ram, pid_alive, encode) -> int:
    paths = cfg.paths
    lock = paths.lock
    paths.fleet_dir.mkdir(parents=True, exist_ok=True)
    if lock.exists():
        pid = _lock_owner(lock)
        if pid > 0 and pid_alive(pid):
            _err("another panel or fleet orchestrator is already running; stop it first")
            return EXIT_ERROR
    lock.write_text(str(os.getpid()), encoding="utf-8")
    stop = threading.Event()
    restore = None
    server = None
    service = None
    try:
        def read_emus():
            return instance_online(cfg, runner)

        service_holder = {}
        orch = None

        def cached_ram():
            return service_holder["svc"].cached_free_ram()

        if orchestrator_factory is not None:
            orch = orchestrator_factory(cfg, cached_ram)
        else:
            from bot.fleet.orchestrator import FleetOrchestrator
            orch = FleetOrchestrator(cfg, free_ram=cached_ram, autostart=False)
        service = ControlService(cfg, orch, free_ram=free_ram, emu_reader=read_emus,
                                 proc_scanner=scan,
                                 adb_devices=lambda: devices_online(runner, cfg.adb_path))
        service_holder["svc"] = service
        service.sample()  # RAM and emulators are known before anything can start

        def capture(i: int) -> bytes:
            r = runner(screencap_argv(cfg.adb_path, cfg.serial(i)),
                       CAPTURE_TIMEOUT_S)
            if r.returncode != 0 or not r.stdout:
                raise RuntimeError("screencap failed")
            return r.stdout

        preview = PreviewCache(capture, encode, min_interval_s=cfg.preview_min_interval_s)
        try:
            server = make_server(service, preview, new_token(), cfg.port, STATIC_DIR,
                                 audit=_audit_sink(paths.fleet_dir))
        except OSError:
            _err(f"cannot listen on port {cfg.port} (is another panel running?)")
            return EXIT_ERROR

        for p in scan():
            if p.kind == "control" and p.index in cfg.active and cfg.is_allowed(p.index):
                orch.adopt(p.index, AdoptedProc(p.pid, paths.status_file(p.index)))

        restore = _install_signals(stop)
        threading.Thread(target=server.serve_forever, name="control-web", daemon=True).start()
        service.start()
        print(f"Control panel: http://127.0.0.1:{cfg.port}/")
        print("Closing this window (or Ctrl+C) stops every bot gracefully. "
              "Closing only the browser stops nothing.")
        sys.stdout.flush()
        return EXIT_OK if orch.serve(stop.is_set, service.drain) == 0 else EXIT_ERROR
    finally:
        if restore is not None:
            restore()
        if server is not None:
            server.shutdown()
            server.server_close()
        if service is not None:
            service.close()
        if _lock_owner(lock) == os.getpid():
            try:
                lock.unlink()
            except OSError:
                pass
