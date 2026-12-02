"""Finds bot processes that are already running (read-only /proc scan) and adopts them.

parse_bot_procs() is pure: it takes (pid, argv) pairs. Kinds:
  control    `-m bot --config runtime/fleet/<i>/bot.yaml`  (started by the fleet or the panel)
  foreign    any other `-m bot` (for example the Bot-Menu bot): the panel never touches it
  fleet_cli  `-m bot.fleet run`: a fleet orchestrator is running
"""
from __future__ import annotations

import json
import os
import re
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

_CFG_RE = re.compile(r"(?:^|/)runtime/fleet/(\d{1,3})/bot\.yaml$")


@dataclass(frozen=True)
class BotProc:
    pid: int
    kind: str  # control | foreign | fleet_cli
    index: int | None = None


def _config_arg(argv: list) -> str | None:
    for n, a in enumerate(argv):
        if a == "--config" and n + 1 < len(argv):
            return argv[n + 1]
        if a.startswith("--config="):
            return a[len("--config="):]
    return None


def parse_bot_procs(entries: list) -> list:
    out = []
    for pid, argv in entries:
        if "-m" not in argv:
            continue
        k = argv.index("-m")
        if k + 1 >= len(argv) or not any(os.path.basename(a).startswith("python")
                                         for a in argv[:k]):
            continue
        module, rest = argv[k + 1], argv[k + 2:]
        if module == "bot.fleet":
            if rest and rest[0] == "run":
                out.append(BotProc(pid, "fleet_cli"))
        elif module == "bot":
            cfg = _config_arg(rest)
            m = _CFG_RE.search(cfg) if cfg else None
            if m and ".." not in cfg:
                out.append(BotProc(pid, "control", int(m.group(1))))
            else:
                out.append(BotProc(pid, "foreign"))
    return out


def scan_proc(root: str = "/proc") -> list:
    entries = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for name in names:
        if not name.isdigit():
            continue
        try:
            data = (Path(root) / name / "cmdline").read_bytes()
        except OSError:
            continue
        argv = [a.decode("utf-8", "replace") for a in data.split(b"\0") if a]
        if argv:
            entries.append((int(name), argv))
    return parse_bot_procs(entries)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class AdoptedProc:
    """Popen-like handle (poll/kill) for a bot process we did not start."""

    def __init__(self, pid: int, status_path, alive: Callable[[int], bool] = _pid_alive,
                 kill: Callable[[int, int], None] = os.kill):
        self.pid = pid
        self._status = Path(status_path)
        self._alive = alive
        self._kill = kill
        self._code: int | None = None

    def poll(self) -> int | None:
        if self._code is not None:
            return self._code
        if self._alive(self.pid):
            return None
        code = 0
        try:
            data = json.loads(self._status.read_text(encoding="utf-8"))
            v = data.get("exit") if isinstance(data, dict) else None
            if isinstance(v, int) and not isinstance(v, bool):
                code = v
        except (OSError, ValueError):
            pass
        self._code = code
        return code

    def kill(self) -> None:
        try:
            self._kill(self.pid, signal.SIGKILL)
        except OSError:
            pass
