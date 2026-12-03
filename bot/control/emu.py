"""Which LDPlayer instances are running (read-only `ldconsole list2`; the panel never starts or quits one)."""
from __future__ import annotations

from bot.fleet.errors import FleetError
from bot.fleet.manager import parse_list2
from bot.fleet.proc import CommandTimeout, Runner

LIST_TIMEOUT_S = 30.0


def devices_online(runner: Runner, adb_path: str) -> set:
    """Serials that `adb devices` lists in the ready state (read-only). Raises FleetError on failure."""
    try:
        r = runner([adb_path, "devices"], LIST_TIMEOUT_S)
    except CommandTimeout:
        raise FleetError("adb_timeout") from None
    if r.returncode != 0:
        raise FleetError("adb_failed")
    out = set()
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == "device":
            out.add(parts[0])
    return out


def instance_online(cfg, runner: Runner) -> dict:
    """{index: online} for every listed instance: LDPlayer ones from `ldconsole list2`, physical
    devices (instances with an adb_serial) from `adb devices`. Each source is read only if needed."""
    out: dict = {}
    if any(not s.adb_serial for s in cfg.specs):
        out.update(emulator_running(runner, cfg.ldconsole_path))
    devices = [s for s in cfg.specs if s.adb_serial]
    if devices:
        online = devices_online(runner, cfg.adb_path)
        for s in devices:
            out[s.index] = s.adb_serial in online
    return out


def emulator_running(runner: Runner, ldconsole_path: str) -> dict:
    """{index: running}. Raises FleetError when ldconsole cannot be read."""
    try:
        r = runner([ldconsole_path, "list2"], LIST_TIMEOUT_S)
    except CommandTimeout:
        raise FleetError("ldconsole_timeout") from None
    if r.returncode != 0:
        raise FleetError("ldconsole_failed")
    return {i.index: i.running for i in parse_list2(r.stdout.decode("utf-8", "replace"))}
