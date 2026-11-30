"""adb/ldconsole driver (D5): the only module that talks to the emulator.

No game logic here. Every command has a timeout and goes through a recovery ladder:
  plain attempt -> retry -> restart adb server (kill-server + connect) -> reboot emulator.
Only *connectivity* failures climb the ladder; ordinary command errors raise at once so we
never reboot the emulator because of, say, a bad activity name.

Lessons baked in: always target `-s <serial>`; read binary output as bytes; never use
`svc wifi/data disable` (it wedges the emulator's adb).
"""
from __future__ import annotations

import math
import ntpath
import os
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

from bot.config import BotConfig

BOOT_SETTLE_S = 8.0  # let the old instance shut down before polling for the new one
BOOT_POLL_S = 3.0

_CONNECTIVITY_RE = re.compile(
    r"offline|device .*not found|no devices|closed|cannot connect|unable to connect|"
    r"unauthorized|authorizing|protocol fault|connection reset|daemon not running",
    re.IGNORECASE,
)


class DriverError(RuntimeError):
    """The driver could not complete a command, even after recovery."""


class CommandTimeout(Exception):
    """A subprocess exceeded its timeout."""


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: bytes
    stderr: bytes


Runner = Callable[[list, float], RunResult]


def default_runner(argv: list, timeout: float) -> RunResult:
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired as e:
        raise CommandTimeout(f"timeout after {timeout}s: {argv}") from e
    except FileNotFoundError as e:
        raise DriverError(f"executable not found: {argv[0]}") from e
    return RunResult(p.returncode, p.stdout, p.stderr)


class _ConnectivityError(Exception):
    pass


class AdbDriver:
    def __init__(self, cfg: BotConfig, runner: Runner = default_runner,
                 sleep: Callable[[float], None] = time.sleep):
        self._cfg = cfg
        self._run = runner
        self._sleep = sleep
        self._ldconsole = ntpath.join(cfg.ldplayer_path, "ldconsole.exe")

    # ---- public API ---------------------------------------------------------

    def screencap(self):
        """Return the current screen as a BGR ndarray."""
        for attempt in range(2):
            data = self._adb("exec-out", "screencap", "-p")
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
            if img is not None:
                return img
        raise DriverError("screencap returned an invalid image twice")

    def tap(self, x: int, y: int) -> None:
        self._adb("shell", "input", "tap", str(int(x)), str(int(y)))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self._adb("shell", "input", "swipe", *(str(int(v)) for v in (x1, y1, x2, y2, duration_ms)))

    def key_event(self, keycode: int) -> None:
        """Send an Android key event (e.g. 4 = Back)."""
        self._adb("shell", "input", "keyevent", str(int(keycode)))

    def current_app(self) -> str | None:
        out = self._adb("shell", "dumpsys", "window").decode("utf-8", "replace")
        m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)/", out)
        return m.group(1) if m else None

    def start_app(self) -> None:
        self._adb("shell", "am", "start", "-n", f"{self._cfg.package}/{self._cfg.activity}")

    def stop_app(self) -> None:
        self._adb("shell", "am", "force-stop", self._cfg.package)

    def screen_size(self) -> tuple[int, int]:
        out = self._adb("shell", "wm", "size").decode("utf-8", "replace")
        m = re.search(r"Override size:\s*(\d+)x(\d+)", out) or re.search(
            r"Physical size:\s*(\d+)x(\d+)", out)
        if not m:
            raise DriverError(f"cannot parse screen size from: {out!r}")
        return int(m.group(1)), int(m.group(2))

    def reboot_emulator(self) -> None:
        """Last-resort recovery: reboot the LDPlayer instance and wait until adb answers."""
        argv = [self._ldconsole, "reboot", "--index", str(self._cfg.ldplayer_index)]
        r = self._run(argv, self._cfg.adb_timeout_s)
        if r.returncode != 0:
            raise DriverError(f"ldconsole reboot failed: {r.stderr.decode('utf-8', 'replace')}")
        self._sleep(BOOT_SETTLE_S)
        polls = max(1, math.ceil(self._cfg.boot_timeout_s / BOOT_POLL_S))
        for _ in range(polls):
            if self._boot_probe():
                return
            self._sleep(BOOT_POLL_S)
        raise DriverError(f"emulator did not boot within {self._cfg.boot_timeout_s}s")

    # ---- internals ----------------------------------------------------------

    def _boot_probe(self) -> bool:
        t = self._cfg.adb_timeout_s
        try:
            self._run([self._cfg.adb_path, "connect", self._cfg.serial], t)
            r = self._run([self._cfg.adb_path, "-s", self._cfg.serial, "shell", "echo", "ok"], t)
        except CommandTimeout:
            return False
        return r.returncode == 0 and b"ok" in r.stdout

    def _restart_server(self) -> None:
        t = self._cfg.adb_timeout_s
        for argv in ([self._cfg.adb_path, "kill-server"],
                     [self._cfg.adb_path, "connect", self._cfg.serial]):
            try:
                self._run(argv, t)
            except CommandTimeout:
                pass  # best effort; the next attempt tells us whether it worked

    def _attempt(self, argv: list) -> bytes:
        try:
            r = self._run(argv, self._cfg.adb_timeout_s)
        except CommandTimeout as e:
            raise _ConnectivityError(str(e)) from e
        if r.returncode == 0:
            return r.stdout
        text = (r.stderr + r.stdout).decode("utf-8", "replace").strip()
        if _CONNECTIVITY_RE.search(text):
            raise _ConnectivityError(text)
        raise DriverError(f"adb command failed ({r.returncode}): {text}")

    def _adb(self, *args: str) -> bytes:
        argv = [self._cfg.adb_path, "-s", self._cfg.serial, *args]
        last: Exception | None = None
        for step in ("plain", "retry", "restart_server", "reboot"):
            if step == "restart_server":
                self._restart_server()
            elif step == "reboot":
                self.reboot_emulator()
            try:
                return self._attempt(argv)
            except _ConnectivityError as e:
                last = e
        raise DriverError(f"adb unreachable after full recovery: {last}")
