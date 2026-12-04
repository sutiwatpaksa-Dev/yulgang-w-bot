"""Preflight (box roadmap plan D): read-only checks of ONE device before the bot may start.

Only these adb commands are ever sent: `devices`, `shell wm size`, `shell settings get ...`,
`shell dumpsys package <game>`. Nothing is tapped, set or changed. The report carries fixed reason
codes and the game version only: never serials, raw device output or paths.

Not covered yet (they need a screen frame): Thai UI language and the HUD position check.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

from bot.config import BotConfig, ConfigError, load_config

CALL_TIMEOUT_S = 15.0
ASPECT_TOLERANCE = 0.01  # same tolerance as tools/box_probe.py
MIN_SCREEN_OFF_MS = 30 * 60 * 1000  # the screen may not turn off sooner than this
_VERSION_RE = re.compile(r"versionName=([0-9][0-9A-Za-z._-]{0,31})")

Runner = Callable[[list, float], object]  # (argv, timeout) -> obj with .returncode and .stdout


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool | None  # None = could not be read (counts as not ready)
    reason: str = ""  # fixed code when not ok
    detail: str = ""  # short, safe (e.g. the game version)


@dataclass(frozen=True)
class Result:
    checks: tuple

    @property
    def ready(self) -> bool:
        return bool(self.checks) and all(c.ok is True for c in self.checks)


def default_runner(argv: list, timeout: float):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False,
                          stdin=subprocess.DEVNULL)


def _text(runner: Runner, argv: list) -> str | None:
    try:
        r = runner(argv, CALL_TIMEOUT_S)
    except Exception:
        return None
    out = getattr(r, "stdout", None)
    if getattr(r, "returncode", 1) != 0 or not isinstance(out, str):
        return None
    return out


def _is_16_9(w: int, h: int) -> bool:
    long_, short = max(w, h), min(w, h)
    return short > 0 and abs(long_ / short - 16 / 9) / (16 / 9) <= ASPECT_TOLERANCE


def check_device(listing: str | None, serial: str) -> Check:
    if listing is None:
        return Check("device", None, "unreadable")
    for line in listing.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == serial:
            if parts[1] == "device":
                return Check("device", True)
            return Check("device", False, parts[1] if parts[1] in ("unauthorized", "offline")
                         else "bad_state")
    return Check("device", False, "not_listed")


def check_screen_size(text: str | None) -> Check:
    if text is None:
        return Check("screen_size", None, "unreadable")
    sizes = {}
    for line in text.splitlines():
        m = re.match(r"\s*(Physical|Override) size:\s*(\d+)x(\d+)", line)
        if m:
            sizes[m.group(1)] = (int(m.group(2)), int(m.group(3)))
    size = sizes.get("Override") or sizes.get("Physical")
    if size is None:
        return Check("screen_size", None, "unreadable")
    return Check("screen_size", True) if _is_16_9(*size) else Check("screen_size", False, "not_16_9")


def check_stay_awake(stay: str | None, timeout: str | None) -> Check:
    if stay is None or timeout is None:
        return Check("stay_awake", None, "unreadable")
    s, t = stay.strip(), timeout.strip()
    if not re.fullmatch(r"\d+", t):
        return Check("stay_awake", None, "unreadable")
    if not (re.fullmatch(r"\d+", s) and int(s) > 0):  # "null" = never set
        return Check("stay_awake", False, "sleeps_when_plugged")
    if int(t) < MIN_SCREEN_OFF_MS:
        return Check("stay_awake", False, "screen_off_timeout_short")
    return Check("stay_awake", True)


def check_game(text: str | None, package: str) -> Check:
    if text is None:
        return Check("game", None, "unreadable")
    if f"[{package}]" not in text:
        return Check("game", False, "not_installed")
    m = _VERSION_RE.search(text)
    return Check("game", True, detail=m.group(1) if m else "")


def run_preflight(cfg: BotConfig, runner: Runner = default_runner) -> Result:
    adb, serial = cfg.adb_path, cfg.serial
    physical = bool(cfg.adb_serial)
    base = [adb, "-s", serial]
    device = check_device(_text(runner, [adb, "devices"]), serial)
    if device.ok is not True:  # nothing else can be asked of a device that is not there
        return Result((device,))
    checks = [device,
              check_screen_size(_text(runner, [*base, "shell", "wm", "size"]))]
    if physical:  # LDPlayer instances do not sleep
        checks.append(check_stay_awake(
            _text(runner, [*base, "shell", "settings", "get", "global",
                           "stay_on_while_plugged_in"]),
            _text(runner, [*base, "shell", "settings", "get", "system", "screen_off_timeout"])))
    checks.append(check_game(_text(runner, [*base, "shell", "dumpsys", "package", cfg.package]),
                             cfg.package))
    return Result(tuple(checks))


def render(result: Result) -> str:
    lines = ["READY" if result.ready else "NOT READY"]
    for c in result.checks:
        mark = {True: "ok", False: "FAIL", None: "?"}[c.ok]
        extra = c.reason or c.detail
        lines.append(f"  {c.name}: {mark}" + (f" ({extra})" if extra else ""))
    return "\n".join(lines)


def main(argv=None, runner: Runner = default_runner) -> int:
    ap = argparse.ArgumentParser(prog="python -m bot.preflight",
                                 description="Read-only readiness check of one device.")
    ap.add_argument("--config", required=True, help="the bot config of that device")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
    except (ConfigError, OSError) as e:
        print(f"config error: {type(e).__name__}", file=sys.stderr)
        return 3
    result = run_preflight(cfg, runner)
    print(render(result))
    return 0 if result.ready else 1


if __name__ == "__main__":
    sys.exit(main())
