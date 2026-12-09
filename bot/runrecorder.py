"""RunRecorder: turns what the runner sees (steps, driver events, captures, alerts, the end of the
run) into events.jsonl lines and an atomically refreshed run-summary.json (docs/logging.md).

Everything here is best effort: no method ever raises into the bot loop, and nothing that comes
from the screen is recorded (only state names, action labels, numbers and fixed alert texts).
This module imports no cv2/numpy (actions are described by class name and attributes).
"""
from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from bot.runlog import sanitize

log = logging.getLogger("bot.runrecorder")

MAX_ACTIONS = 10
EXIT_UNKNOWN = -2
ADB_ERROR_KINDS = frozenset({"adb_retry", "adb_failure", "screencap_retry"})
# non-secret config keys copied into the run_start event (no paths, no serials, no accounts)
CONFIG_SUMMARY_KEYS = (
    "mode", "farm_monster", "revive_mode", "poll_interval_s", "stall_seconds", "death_window_s",
    "max_deaths_in_window", "hp_low_ratio", "on_unknown", "unknown_halt_s", "unknown_back_s",
    "unknown_restart_s", "recovery_give_up_s", "dungeon_max_s", "adb_timeout_s",
    "notify_stall_s", "notify_no_progress_s", "notify_no_signal_s", "notify_state_stuck_s", "heartbeat_interval_s")


def describe_action(a) -> str:
    """'Tap(1208,328) bot_go_now', 'Wait(2.5)', 'Back', 'Capture <reason>', 'Halt <reason>'."""
    try:
        name = type(a).__name__
        if name == "Tap":
            s = f"Tap({a.x},{a.y})"
            return f"{s} {a.label}" if a.label else s
        if name == "Wait":
            return f"Wait({a.seconds:g})"
        if name == "Capture":
            return f"Capture {a.reason}"[:100]
        if name == "Halt":
            return f"Halt {a.reason}"[:100]
        return name
    except Exception:
        return "?"


def read_free_ram_mb(path: str | Path = "/proc/meminfo") -> int | None:
    """MemAvailable in MB from /proc/meminfo (Linux/WSL); None when unavailable."""
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except Exception:
        pass
    return None


def git_commit(repo: str | Path | None = None, timeout: float = 2.0) -> str | None:
    """Short commit hash of the bot checkout, best effort (None without git / outside a repo)."""
    try:
        cwd = str(repo or Path(__file__).resolve().parents[1])
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=cwd, capture_output=True,
                           text=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL)
        out = r.stdout.strip()
        return out if r.returncode == 0 and out and len(out) <= 40 else None
    except Exception:
        return None


def collect_env_info() -> dict:
    info = {"commit": git_commit(), "python": platform.python_version(), "opencv": None}
    try:
        import cv2  # already imported by the bot itself; absent where the CLI runs without it
        info["opencv"] = cv2.__version__
    except Exception:
        pass
    return info


class RunRecorder:
    def __init__(self, runlog, cfg, clock: Callable[[], float], wall: Callable[[], float],
                 run_id: str, summary_path: str | Path, counters: Callable[[], dict] | None = None,
                 driver_stats: Callable[[], dict] | None = None,
                 free_ram: Callable[[], int | None] = read_free_ram_mb):
        self._log, self._cfg, self._clock, self._wall = runlog, cfg, clock, wall
        self._run_id = run_id
        self._summary_path = Path(summary_path)
        self._counters = counters or (lambda: {})
        self._driver_stats = driver_stats or (lambda: {})
        self._free_ram = free_ram
        self._start = clock()
        self._started_at = self._iso()
        self._ended_at: str | None = None
        self._exit: int | None = None
        self._interval = float(getattr(cfg, "heartbeat_interval_s", 60.0)) or 60.0
        self._next_hb = self._start + self._interval
        self._prev: str | None = None
        self._entered = self._start
        self._seconds: dict[str, float] = {}
        self._changes = self._captures = self._heartbeats = 0
        self._halt_reason: str | None = None
        self._halt_logged = False
        self._finished = False
        self._driver_events: dict[str, int] = {}
        self._alerts: dict[str, int] = {}
        self._reset_window()
        self._last_driver: dict = {}
        self._warned: set[str] = set()

    # ---- plumbing -----------------------------------------------------------------------------
    def _iso(self) -> str:
        return datetime.fromtimestamp(self._wall()).astimezone().isoformat(timespec="seconds")

    def _warn_once(self, what: str, e: Exception) -> None:
        if what not in self._warned:
            self._warned.add(what)
            log.warning("run recorder: %s failed (%s)", what, type(e).__name__)

    def _reset_window(self) -> None:
        self._frames = 0
        self._loop_sum = self._loop_max = 0.0
        self._loop_n = 0
        self._sc_sum = self._sc_max = 0.0
        self._sc_n = 0
        self._adb_errors = 0

    def _emit(self, kind: str, **fields) -> None:
        try:
            self._log.event(kind, **fields)
        except Exception as e:
            self._warn_once("event", e)

    # ---- run start ----------------------------------------------------------------------------
    def start(self, info: dict | None = None) -> None:
        try:
            info = info if info is not None else collect_env_info()
            try:  # the first heartbeat reports deltas against the driver's state at the start
                self._last_driver = {k: v for k, v in dict(self._driver_stats()).items()
                                     if isinstance(v, (int, float)) and not isinstance(v, bool)}
            except Exception:
                pass
            cfg = self._cfg
            summary = {k: getattr(cfg, k, None) for k in CONFIG_SUMMARY_KEYS}
            self._emit("run_start", mode=getattr(cfg, "mode", None),
                       serial=getattr(cfg, "serial", None), package=getattr(cfg, "package", None),
                       commit=info.get("commit"), python=info.get("python"),
                       opencv=info.get("opencv"), pid=os.getpid(), config=summary)
            self.write_summary()
        except Exception as e:
            self._warn_once("start", e)

    # ---- the loop -----------------------------------------------------------------------------
    def step(self, result) -> None:
        try:
            self._step(result)
        except Exception as e:
            self._warn_once("step", e)

    def _step(self, result) -> None:
        now = self._clock()
        state = result.snapshot.state.name
        if state != self._prev:
            dwell = None
            if self._prev is not None:
                dwell = max(0.0, now - self._entered)
                self._seconds[self._prev] = self._seconds.get(self._prev, 0.0) + dwell
            acts = [describe_action(a) for a in list(result.actions)[:MAX_ACTIONS]]
            if len(result.actions) > MAX_ACTIONS:
                acts.append(f"+{len(result.actions) - MAX_ACTIONS} more")
            self._emit("state", **{"from": self._prev}, to=state, actions=acts,
                       dwell_s=None if dwell is None else round(dwell, 1))
            self._changes += 1
            self._prev, self._entered = state, now
        self._frames += 1
        step_ms = getattr(result, "step_ms", 0.0) or 0.0
        sc_ms = getattr(result, "screencap_ms", 0.0) or 0.0
        if step_ms > 0:
            self._loop_n += 1
            self._loop_sum += step_ms
            self._loop_max = max(self._loop_max, step_ms)
        if sc_ms > 0:
            self._sc_n += 1
            self._sc_sum += sc_ms
            self._sc_max = max(self._sc_max, sc_ms)
        if result.halt and not self._halt_logged:
            self._halt_logged = True
            self._halt_reason = result.halt
            self._emit("halt", reason=result.halt, state=state, driver_failure=False)
        if now >= self._next_hb:
            self._next_hb = now + self._interval
            self._heartbeat(now, state)

    def _heartbeat(self, now: float, state: str) -> None:
        cur = {}
        try:
            cur = {k: v for k, v in dict(self._driver_stats()).items()
                   if isinstance(v, (int, float)) and not isinstance(v, bool)}
        except Exception:
            pass
        delta = {}
        for k, v in cur.items():
            d = round(v - self._last_driver.get(k, 0), 3)
            if d:
                delta[k] = d
        self._last_driver = cur
        hb = {"state": state, "frames": self._frames, "uptime_s": round(now - self._start, 1),
              "loop_ms_avg": round(self._loop_sum / self._loop_n, 1) if self._loop_n else None,
              "loop_ms_max": round(self._loop_max, 1) if self._loop_n else None,
              "screencap_ms_avg": round(self._sc_sum / self._sc_n, 1) if self._sc_n else None,
              "screencap_ms_max": round(self._sc_max, 1) if self._sc_n else None,
              "driver": delta, "adb_errors": self._adb_errors}
        try:
            ram = self._free_ram()
        except Exception:
            ram = None
        if ram is not None:
            hb["free_ram_mb"] = ram
        self._heartbeats += 1
        self._emit("heartbeat", **hb)
        self._reset_window()
        self.write_summary()

    # ---- other sources -------------------------------------------------------------------------
    def driver_event(self, kind: str, **fields) -> None:
        try:
            self._driver_events[kind] = self._driver_events.get(kind, 0) + 1
            if kind in ADB_ERROR_KINDS:
                self._adb_errors += 1
            self._emit(kind, **fields)
        except Exception as e:
            self._warn_once("driver_event", e)

    def capture(self, reason: str, file: str) -> None:
        try:
            self._captures += 1
            name = str(file).replace("\\", "/").rsplit("/", 1)[-1]
            self._emit("capture", reason=reason, file=name)
        except Exception as e:
            self._warn_once("capture", e)

    def alert(self, kind: str, text: str, n: int = 0, state: str = "") -> None:
        try:
            self._alerts[kind] = self._alerts.get(kind, 0) + 1
            self._emit("alert", alert=kind, text=text, n=n, state=state)
        except Exception as e:
            self._warn_once("alert", e)

    def alert_event(self, event) -> None:
        """Adapter for notify.Notifier(on_alert=...): fixed text, state name and an integer only."""
        from bot.notify import public_text
        self.alert(event.kind, public_text(event), event.n, event.state)

    # ---- the end ---------------------------------------------------------------------------------
    def finish(self, code: int, reason: str | None) -> None:
        try:
            if self._finished:
                return
            self._finished = True
            now = self._clock()
            if self._prev is not None:
                self._seconds[self._prev] = (self._seconds.get(self._prev, 0.0)
                                             + max(0.0, now - self._entered))
                self._entered = now
            if reason and not self._halt_logged:
                self._halt_logged = True
                self._halt_reason = reason
                self._emit("halt", reason=reason, state=self._prev,
                           driver_failure=str(reason).startswith("driver failure"))
            self._exit = code
            self._ended_at = self._iso()
            try:
                stats = dict(self._counters())
            except Exception:
                stats = {}
            self._emit("run_end", exit_code=code, reason=reason,
                       run_s=round(now - self._start, 1), stats=stats)
            self.write_summary()
        except Exception as e:
            self._warn_once("finish", e)

    def close(self) -> None:
        try:
            if not self._finished:  # the run ended without finish(): record that it did
                self.finish(EXIT_UNKNOWN, "ended without a final status")
            self._log.close()
        except Exception as e:
            self._warn_once("close", e)

    # ---- run-summary.json -------------------------------------------------------------------------
    def summary(self) -> dict:
        now = self._clock()
        seconds = dict(self._seconds)
        if self._prev is not None and not self._finished:
            seconds[self._prev] = seconds.get(self._prev, 0.0) + max(0.0, now - self._entered)
        try:
            counters = dict(self._counters())
        except Exception:
            counters = {}
        try:
            drv = dict(self._driver_stats())
        except Exception:
            drv = {}
        return sanitize({
            "run_id": self._run_id, "started_at": self._started_at, "ended_at": self._ended_at,
            "updated_at": self._iso(), "duration_s": round(now - self._start, 1),
            "exit_code": self._exit, "last_state": self._prev, "halt_reason": self._halt_reason,
            "seconds_per_state": {k: round(v, 1) for k, v in seconds.items()},
            "counters": counters, "driver_stats": drv, "driver_events": dict(self._driver_events),
            "alerts": dict(self._alerts), "captures": self._captures,
            "state_changes": self._changes, "heartbeats": self._heartbeats})

    def write_summary(self) -> None:
        try:
            data = json.dumps(self.summary(), ensure_ascii=False, allow_nan=False)
            tmp = self._summary_path.with_name(self._summary_path.name + ".tmp")
            tmp.write_text(data, encoding="utf-8")
            os.replace(tmp, self._summary_path)
        except Exception as e:
            self._warn_once("summary", e)
