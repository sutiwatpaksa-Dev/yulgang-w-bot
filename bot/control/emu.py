"""Which LDPlayer instances are running (read-only `ldconsole list2`; the panel never starts or quits one)."""
from __future__ import annotations

from bot.fleet.errors import FleetError
from bot.fleet.manager import parse_list2
from bot.fleet.proc import CommandTimeout, Runner

LIST_TIMEOUT_S = 30.0


def emulator_running(runner: Runner, ldconsole_path: str) -> dict:
    """{index: running}. Raises FleetError when ldconsole cannot be read."""
    try:
        r = runner([ldconsole_path, "list2"], LIST_TIMEOUT_S)
    except CommandTimeout:
        raise FleetError("ldconsole_timeout") from None
    if r.returncode != 0:
        raise FleetError("ldconsole_failed")
    return {i.index: i.running for i in parse_list2(r.stdout.decode("utf-8", "replace"))}
