"""InstanceManager: a thin, safe wrapper over ldconsole.exe and adb.exe for the fleet (D35).

* Every call is an argv list with an explicit timeout (never a shell string).
* Every instance-touching call is guarded: index 0 (the main account) and any index that is not
  in the fleet's `allowed` set raise FleetError("not_allowed") BEFORE a process is started.
* Errors carry fixed messages (see bot.fleet.errors): no paths, no command output.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Iterable

from bot.fleet.errors import FleetError
from bot.fleet.proc import CommandTimeout, Runner, RunResult

PROTECTED_INDEX = 0
BOOT_POLL_S = 3.0
LIST2_TAIL_FIELDS = 8  # top_wnd,bind_wnd,running,pid,vbox_pid,w,h,dpi


@dataclass(frozen=True)
class Instance:
    index: int
    name: str
    running: bool
    pid: int
    width: int
    height: int
    dpi: int


def _int(s: str) -> int | None:
    try:
        return int(s.strip())
    except ValueError:
        return None


def parse_list2(text: str) -> list:
    """Parse `ldconsole list2` (CSV: index,name,top_wnd,bind_wnd,running,pid,vbox_pid,w,h,dpi).

    The name may itself contain commas, so the 8 numeric fields are taken from the right and
    everything in between is the name. Lines that do not fit are skipped.
    """
    out = []
    for line in text.splitlines():
        line = line.strip("\r\n")
        fields = line.split(",")
        if len(fields) < 2 + LIST2_TAIL_FIELDS:
            continue
        idx = _int(fields[0])
        tail = [_int(f) for f in fields[-LIST2_TAIL_FIELDS:]]
        if idx is None or idx < 0 or any(v is None for v in tail):
            continue
        _top, _bind, running, pid, _vbox, w, h, dpi = tail
        if running not in (0, 1):
            continue
        name = ",".join(fields[1:-LIST2_TAIL_FIELDS])
        out.append(Instance(idx, name, running == 1, pid, w, h, dpi))
    return out


class InstanceManager:
    def __init__(self, runner: Runner, ldconsole_path: str, adb_path: str,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, *, allowed: Iterable[int],
                 ldconsole_timeout_s: float = 30.0, copy_timeout_s: float = 180.0,
                 adb_timeout_s: float = 15.0, poll_s: float = BOOT_POLL_S):
        self._run = runner
        self._ld = ldconsole_path
        self._adb = adb_path
        self._sleep = sleep
        self._clock = clock
        self._allowed = frozenset(int(i) for i in allowed)
        self._ld_t = ldconsole_timeout_s
        self._copy_t = copy_timeout_s
        self._adb_t = adb_timeout_s
        self._poll = poll_s

    # ---- guard ----------------------------------------------------------------------------------
    def _guard(self, idx) -> int:
        if (not isinstance(idx, int) or isinstance(idx, bool) or idx == PROTECTED_INDEX
                or idx not in self._allowed):
            raise FleetError("not_allowed")
        return idx

    # ---- process plumbing -------------------------------------------------------------------------
    def _ldconsole(self, args: list, timeout: float | None = None) -> RunResult:
        try:
            r = self._run([self._ld, *args], timeout or self._ld_t)
        except CommandTimeout:
            raise FleetError("ldconsole_timeout") from None
        if r.returncode != 0:
            raise FleetError("ldconsole_failed")
        return r

    def _adb_run(self, args: list) -> RunResult:
        try:
            return self._run([self._adb, *args], self._adb_t)
        except CommandTimeout:
            raise FleetError("adb_timeout") from None

    # ---- ldconsole ----------------------------------------------------------------------------------
    def list(self) -> list:
        r = self._ldconsole(["list2"])
        return parse_list2(r.stdout.decode("utf-8", "replace"))

    def copy(self, name: str, src) -> None:
        """Clone instance `src` (template, read-only for the source) into a new one."""
        self._ldconsole(["copy", "--name", str(name), "--from", str(src)], self._copy_t)

    def add(self, name: str) -> None:
        self._ldconsole(["add", "--name", str(name)])

    def modify(self, idx: int, cpu: int, memory: int, resolution) -> None:
        self._guard(idx)
        w, h, dpi = resolution
        self._ldconsole(["modify", "--index", str(idx), "--cpu", str(cpu), "--memory",
                         str(memory), "--resolution", f"{w},{h},{dpi}"])

    def launch(self, idx: int) -> None:
        self._guard(idx)
        self._ldconsole(["launch", "--index", str(idx)])

    def quit(self, idx: int) -> None:
        self._guard(idx)
        self._ldconsole(["quit", "--index", str(idx)])

    def is_running(self, idx: int) -> bool:
        self._guard(idx)
        r = self._ldconsole(["isrunning", "--index", str(idx)])
        word = r.stdout.decode("utf-8", "replace").strip().lower()
        if word == "running":
            return True
        if word == "stop":
            return False
        raise FleetError("bad_output")

    # ---- adb ------------------------------------------------------------------------------------------
    def serial(self, idx: int) -> str:
        self._guard(idx)
        return f"127.0.0.1:{5555 + 2 * idx}"

    def boot_ready(self, idx: int) -> bool:
        """One non-blocking probe: running, adb connects and sys.boot_completed is 1."""
        serial = self.serial(idx)
        if not self.is_running(idx):
            return False
        try:
            self._adb_run(["connect", serial])
            r = self._adb_run(["-s", serial, "shell", "getprop", "sys.boot_completed"])
        except FleetError as e:
            if e.kind == "adb_timeout":
                return False
            raise
        return r.returncode == 0 and r.stdout.decode("utf-8", "replace").strip() == "1"

    def wait_boot(self, idx: int, timeout: float) -> None:
        self._guard(idx)
        deadline = self._clock() + timeout
        while True:
            if self.boot_ready(idx):
                return
            if self._clock() >= deadline:
                raise FleetError("boot_timeout")
            self._sleep(self._poll)

    def start_game(self, idx: int, package: str) -> None:
        """Launch the game's launcher activity (calibration only)."""
        serial = self.serial(idx)
        r = self._adb_run(["-s", serial, "shell", "monkey", "-p", str(package), "-c",
                           "android.intent.category.LAUNCHER", "1"])
        if r.returncode != 0:
            raise FleetError("adb_failed")
