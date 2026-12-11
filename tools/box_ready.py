#!/usr/bin/env python3
"""box_ready: read-only "is this PC ready for a box-phone run?" report (stdlib + bot.control).

    python tools/box_ready.py [--config configs/control.local.yaml] [--no-fetch]

Checks, in this order, and prints OK / INFO / WARN / FAIL lines (exit 0 = all OK, 1 = warnings, 2 = a
failure): the git checkout against origin/main, the control config, every registered phone / emulator
against `adb devices` (or `ldconsole list2`), devices adb sees that the panel does not know, and
whether a panel is already running (it must be restarted to load new code and new task names).
It only runs `git fetch` / `rev-list` / `status` and `adb devices` / `ldconsole list2`: no tap, no
install, no checkout, no pull. Updating the code stays a manual `git pull --ff-only`."""
from __future__ import annotations

import argparse
import socket
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.control.config import load_control_config  # noqa: E402
from bot.control.emu import emulator_running  # noqa: E402
from bot.fleet.errors import FleetError  # noqa: E402
from bot.fleet.proc import default_runner  # noqa: E402

GIT_TIMEOUT_S = 30.0
ADB_TIMEOUT_S = 15.0


@dataclass(frozen=True)
class Item:
    level: str   # OK | INFO | WARN | FAIL
    text: str


def exit_code(items) -> int:
    ls = {i.level for i in items}
    return 2 if "FAIL" in ls else 1 if "WARN" in ls else 0


def _git(run, root, *args):
    return run(["git", "-C", str(root), *args], GIT_TIMEOUT_S)


def git_items(run, root, fetch: bool = True) -> tuple:
    """(items, behind) for the checkout against origin/main."""
    items = []
    behind = 0
    try:
        if fetch:
            _git(run, root, "fetch", "origin")
        r = _git(run, root, "rev-list", "--left-right", "--count", "HEAD...origin/main")
        ahead, behind = (int(x) for x in r.stdout.decode().split())
        if behind:
            items.append(Item("WARN", f"code is {behind} commit(s) behind origin/main: git pull --ff-only, then restart the panel"))
        else:
            items.append(Item("OK", "code is up to date with origin/main" + (f" ({ahead} local commit(s) ahead)" if ahead else "")))
        dirty = [ln for ln in _git(run, root, "status", "--porcelain", "--untracked-files=no").stdout.decode().splitlines() if ln.strip()]
        if dirty:
            items.append(Item("WARN", f"{len(dirty)} tracked file(s) changed locally (not committed)"))
    except (FleetError, ValueError, OSError):
        items.append(Item("WARN", "git state could not be read"))
    return items, behind


def adb_states(run, adb_path) -> dict:
    r = run([adb_path, "devices"], ADB_TIMEOUT_S)
    if r.returncode != 0:
        raise FleetError("adb_failed")
    out = {}
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] != "List":
            out[parts[0]] = parts[1]
    return out


def device_items(cfg, run) -> list:
    items = []
    phones = [s for s in cfg.specs if s.adb_serial]
    states = {}
    try:
        if phones or any(not s.adb_serial for s in cfg.specs):
            states = adb_states(run, cfg.adb_path)
    except (FleetError, OSError):
        return [Item("FAIL", "`adb devices` failed: check adb_path and that no second adb server is running")]
    for s in phones:
        st = states.get(s.adb_serial)
        if st == "device":
            items.append(Item("OK", f"{s.label} (index {s.index}) is online"))
        elif st is None:
            items.append(Item("FAIL", f"{s.label} (index {s.index}) is not listed by adb"))
        else:
            items.append(Item("FAIL", f"{s.label} (index {s.index}) is {st} (accept the USB debugging prompt / replug)"))
    if any(not s.adb_serial for s in cfg.specs):
        try:
            running = emulator_running(run, cfg.ldconsole_path)
        except (FleetError, OSError):
            return items + [Item("FAIL", "`ldconsole list2` failed: check ldplayer_path")]
        for s in cfg.specs:
            if not s.adb_serial:
                items.append(Item("OK" if running.get(s.index) else "INFO",
                                  f"{s.label} (index {s.index}) emulator {'running' if running.get(s.index) else 'is closed (open it before Start)'}"))
    known = {s.adb_serial for s in phones}
    for serial, st in sorted(states.items()):
        if serial not in known and not serial.startswith(("127.0.0.1:", "emulator-")):
            items.append(Item("INFO", f"adb also sees {serial} ({st}) which the panel does not list"))
    return items


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1.0):
            return True
    except OSError:
        return False


def check_ready(cfg, run, panel_up=port_open, fetch: bool = True) -> list:
    items, behind = git_items(run, cfg.repo_root, fetch)
    items += device_items(cfg, run)
    if panel_up(cfg.port):
        items.append(Item("WARN" if behind else "INFO",
                          f"a panel is already running on port {cfg.port}: restart it after pulling new code or new task names"))
    else:
        items.append(Item("OK", f"no panel on port {cfg.port} yet (start it with launcher\\Control-Panel.bat)"))
    return items


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default="configs/control.local.yaml")
    ap.add_argument("--no-fetch", action="store_true", help="do not `git fetch` (offline)")
    args = ap.parse_args(argv)
    path = Path(args.config)
    path = path if path.is_absolute() else ROOT / path
    try:
        cfg = load_control_config(path, repo_root=ROOT)
    except Exception as e:  # noqa: BLE001 - a config error is the report
        print(f"FAIL  control config: {type(e).__name__}: {e}")
        return 2
    items = check_ready(cfg, default_runner, fetch=not args.no_fetch)
    for i in items:
        print(f"{i.level:<5} {i.text}")
    code = exit_code(items)
    print({0: "READY", 1: "READY with warnings", 2: "NOT READY"}[code])
    return code


if __name__ == "__main__":
    sys.exit(main())
