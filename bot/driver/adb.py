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
import os
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

from bot.config import BotConfig, ld_tool
from bot.vision.frames import REFERENCE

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


MAX_ERROR_TEXT = 240
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _is_decodable_png(data: bytes) -> bool:
    if not data.startswith(_PNG_MAGIC):
        return False
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) is not None


def _describe_failure(r: RunResult) -> str:
    """A short, printable description of a failed adb command. Never the raw output: a screencap
    that fails can carry a whole PNG, and one such error once wrote 1.9 MB to the log."""
    text = r.stderr.decode("utf-8", "replace")
    text = "".join(c if c.isprintable() else " " for c in text)
    text = " ".join(text.split())
    if len(text) > MAX_ERROR_TEXT:
        text = text[:MAX_ERROR_TEXT] + "..."
    out = f"stderr={text!r}" if text else "stderr empty"
    if r.stdout:
        out += f"; stdout {len(r.stdout)} bytes"
    return out


class AdbDriver:
    def __init__(self, cfg: BotConfig, runner: Runner = default_runner,
                 sleep: Callable[[float], None] = time.sleep):
        self._cfg = cfg
        self._run = runner
        self._sleep = sleep
        self._physical = bool(cfg.adb_serial)  # a real device / box phone, not an LDPlayer instance
        self._ldconsole = "" if self._physical else ld_tool(cfg.ldplayer_path, "ldconsole.exe")
        self._frame_size: tuple[int, int] | None = None  # (w, h) of the last screencap
        # counters for the run summary (docs/logging): things the driver quietly recovered from
        self.stats: dict[str, int] = {"screencap_salvaged": 0, "screencap_retries": 0}

    # ---- public API ---------------------------------------------------------

    def screencap(self):
        """Return the current screen as a BGR ndarray."""
        last: DriverError | None = None
        for attempt in range(2):
            try:
                data = self._adb("exec-out", "screencap", "-p")
            except DriverError as e:       # a one-off command failure: look once more before giving up
                last = e
                if attempt == 0:
                    self.stats["screencap_retries"] += 1
                    self._sleep(0.5)
                continue
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
            if img is not None:
                self._frame_size = (img.shape[1], img.shape[0])
                return img
            last = DriverError("screencap returned an invalid image")
            if attempt == 0:
                self.stats["screencap_retries"] += 1
        raise DriverError(f"screencap failed twice: {last}")

    def _to_device(self, x: float, y: float) -> tuple[int, int]:
        """Reference (1600x900) coordinates -> the device's own coordinates.

        The frame the bot just looked at has the device's logical size, and `input tap` uses the
        same space, so scaling by that size is exact for a 16:9 screen of any size (other aspect
        ratios are not supported). Before the first screencap, or on a reference-sized frame,
        nothing changes: LDPlayer behaviour is untouched."""
        size = self._frame_size
        if size is None or size == REFERENCE:
            return int(x), int(y)
        return round(x * size[0] / REFERENCE[0]), round(y * size[1] / REFERENCE[1])

    def tap(self, x: int, y: int) -> None:
        dx, dy = self._to_device(x, y)
        self._adb("shell", "input", "tap", str(dx), str(dy))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        a, b = self._to_device(x1, y1), self._to_device(x2, y2)
        self._adb("shell", "input", "swipe", *(str(int(v)) for v in (*a, *b, duration_ms)))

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
        if self._physical:
            raise DriverError("physical device: no automatic reboot (check the cable, the phone "
                              "and the USB hub, then restart the bot)")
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
        steps = [[self._cfg.adb_path, "kill-server"]]
        if ":" in self._cfg.serial:  # `adb connect` is for ip:port serials, never for USB ones
            steps.append([self._cfg.adb_path, "connect", self._cfg.serial])
        for argv in steps:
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
        if "screencap" in argv and _is_decodable_png(r.stdout):
            # Seen 2026-12-02: exit 1 but a complete PNG on stdout and an empty stderr. The picture is
            # good, so use it (and count it) instead of failing the whole bot.
            self.stats["screencap_salvaged"] += 1
            return r.stdout
        # connectivity patterns are looked up in stderr and the head of stdout only
        probe = (r.stderr + r.stdout[:500]).decode("utf-8", "replace")
        if _CONNECTIVITY_RE.search(probe):
            raise _ConnectivityError(_describe_failure(r))
        raise DriverError(f"adb command failed ({r.returncode}): {_describe_failure(r)}")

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
