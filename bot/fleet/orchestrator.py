"""FleetOrchestrator: runs one `python -m bot` process per allowed instance (D35).

Everything with the outside world is injected (Popen factory, clocks, sleep, free-RAM reader,
instance manager, alert sink) so the whole policy is testable with fakes. tick() does one pass of
the state machine; run() loops tick() until every instance has reached a final state.

Interactive mode (autostart=False, used by the control panel): instances start "idle" (no slot,
nothing rendered) and only run after request_start(); serve() ticks until asked to shut down.

States: idle (interactive only) -> queued -> booting (emulator starting) -> running -> (hung | stopping) ->
        backoff -> booting/running ...      final: stopped | needs_human | failed

Exit codes of the bot (bot.runner): 0 stopped -> stopped; 1 halt -> needs_human (NEVER restarted);
2 driver failure (and any unknown code) -> restart with backoff; 3 config error -> failed.

Nothing here logs or writes a path or a command line; fleet_status.json holds counts and enums only.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from collections import deque
from datetime import datetime
from typing import Callable

from bot.fleet.errors import FleetError
from bot.fleet.instance_cfg import FleetConfig
from bot.fleet.proc import default_popen
from bot.fleet.ram import read_free_ram_mb

log = logging.getLogger("bot.fleet")

TICK_S = 2.0
RAM_CHECK_S = 30.0
BOOT_POLL_S = 5.0
HALT_WINDOW_S = 3600.0
BACKOFF_RESET_S = 600.0  # a run at least this long resets the consecutive-failure count
START_GRACE_S = 60.0  # no status.json yet: tolerated this long beyond 3 x its interval
STALE_FACTOR = 3.0

ABORT_TEXT = {
    "low_ram": "Fleet stopped: free RAM fell below the limit",
    "disconnect_storm": "Fleet stopped: many instances were disconnected at once",
    "halt_rate": "Fleet stopped: too many instance halts per hour",
}
TERMINAL = frozenset({"stopped", "needs_human", "failed"})
_HOLDS_SLOT = frozenset({"booting", "running", "hung", "stopping", "backoff"})
_KIND_RE = re.compile(r"[a-z_]{1,24}")


class _Inst:
    def __init__(self, index: int):
        self.index = index
        self.state = "queued"
        self.mode: str | None = None
        self.tasks: dict | None = None  # D52: panel's task switches of the last start
        self.last_exit: int | None = None
        self.restart_after = False
        self.proc = None
        self.started_at = 0.0
        self.restarts = 0
        self.failures = 0
        self.next_start_at = 0.0
        self.boot_deadline = 0.0
        self.last_probe = 0.0
        self.closing_since = 0.0
        self.last_alert: str | None = None
        self.exp: int | None = None
        self.seen_disc = 0


class FleetOrchestrator:
    def __init__(self, cfg: FleetConfig, *, popen: Callable = default_popen,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 wall: Callable[[], float] = time.time,
                 free_ram: Callable[[], int | None] = read_free_ram_mb,
                 manager=None, alert: Callable[[str], None] | None = None,
                 python: str | None = None, autostart: bool = True):
        self._cfg = cfg
        self._autostart = autostart
        self._popen = popen
        self._clock = clock
        self._sleep = sleep
        self._wall = wall
        self._free_ram = free_ram
        self._manager = manager
        self._alert_fn = alert or self._default_alert
        self._python = python or sys.executable
        self._insts: dict[int, _Inst] = {i: _Inst(i) for i in cfg.active}
        if not autostart:
            for x in self._insts.values():
                x.state = "idle"
        self._shutdown = False
        self._begun = False
        self._max_parallel: int | None = None
        self._next_launch_at = float("-inf")
        self._stopping_all = False
        self._halts: deque = deque()
        self._disc: deque = deque()
        self._last_ram_at: float | None = None
        self._status_failed = False
        self.aborted: str | None = None
        self.ram_disabled = False

    # ---- read-only view -------------------------------------------------------------------------
    def states(self) -> dict:
        return {i: x.state for i, x in self._insts.items()}

    def restarts(self, i: int) -> int:
        return self._insts[i].restarts

    def last_alert(self, i: int) -> str | None:
        return self._insts[i].last_alert

    # ---- start / stop ------------------------------------------------------------------------------
    def _begin(self) -> None:
        self._begun = True
        paths = self._cfg.paths
        paths.fleet_dir.mkdir(parents=True, exist_ok=True)
        self._max_parallel = self._cfg.resolve_max_parallel()
        self._unlink(paths.fleet_stop)
        for i, inst in self._insts.items():
            if self._autostart:
                self._cfg.render(i)
                self._unlink(self._cfg.stop_path(i))
            elif inst.state == "idle":  # an adopted (running) bot keeps its files
                self._unlink(self._cfg.stop_path(i))

    @staticmethod
    def _unlink(path) -> None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            log.warning("could not remove a stale control file")

    def request_stop(self) -> None:
        """Graceful stop of the whole fleet (stop files); nothing is restarted afterwards."""
        self._stop_all(self._clock())

    def _stop_all(self, now: float, latch: bool = True) -> None:
        if latch:
            self._stopping_all = True
        for i, inst in self._insts.items():
            inst.restart_after = False
            self._write_stop(i)
            if inst.state in ("queued", "backoff", "booting"):
                inst.state = "stopped"
            elif inst.state in ("running", "hung"):
                inst.state = "stopping"
                inst.closing_since = now

    def _write_stop(self, i: int) -> None:
        try:
            p = self._cfg.stop_path(i)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("stop", encoding="utf-8")
        except OSError:
            log.warning("could not write a stop file")

    # ---- the pass ---------------------------------------------------------------------------------------
    def tick(self) -> None:
        if not self._begun:
            self._begin()
        now = self._clock()
        if not self._stopping_all and self._cfg.paths.fleet_stop.exists():
            if self._autostart:
                self.request_stop()
            else:  # interactive: `bot.fleet stop` stops every bot but does not end the panel
                self._unlink(self._cfg.paths.fleet_stop)
                self._stop_all(now, latch=False)
        for inst in list(self._insts.values()):
            if inst.state == "booting":
                self._tick_booting(inst, now)
            elif inst.state == "running":
                self._tick_running(inst, now)
            elif inst.state in ("hung", "stopping"):
                self._tick_closing(inst, now)
        if self.aborted is None:
            self._check_aborts(now)
        if not self._stopping_all and self.aborted is None:
            self._launch_step(now)
        self._write_fleet_status(now)

    def run(self, should_stop: Callable[[], bool] | None = None) -> int:
        """Loop until every instance reached a final state. 0 ok, 1 aborted or a failed instance."""
        while True:
            if should_stop is not None and not self._stopping_all and should_stop():
                self.request_stop()
            self.tick()
            if all(x.state in TERMINAL for x in self._insts.values()):
                break
            self._sleep(TICK_S)
        failed = any(x.state == "failed" for x in self._insts.values())
        return 1 if self.aborted is not None or failed else 0

    def serve(self, should_stop: Callable[[], bool],
              drain: Callable[[], None] = lambda: None) -> int:
        """Interactive loop: drain() commands, tick(); never ends because all instances finished.
        After should_stop() every bot is stopped gracefully; returns when no instance holds a slot."""
        if not self._begun:
            self._begin()
        while True:
            if not self._shutdown and should_stop():
                self._shutdown = True
                self.request_stop()
            drain()
            self.tick()
            if self._shutdown and not any(x.state in _HOLDS_SLOT for x in self._insts.values()):
                return 0
            self._sleep(TICK_S)

    # ---- interactive commands (called from the orchestrator thread only) ----------------------
    def _get(self, i: int) -> _Inst:
        self._cfg.check_allowed(i)
        inst = self._insts.get(i)
        if inst is None:
            raise FleetError("not_allowed")
        return inst

    def request_start(self, i: int, mode: str | None = None, tasks: dict | None = None) -> bool:
        inst = self._get(i)
        if self._stopping_all or self.aborted is not None:
            return False
        if inst.state not in ("idle", "stopped", "needs_human", "failed"):
            return False
        if not self._begun:
            self._begin()
        if tasks is None:
            self._cfg.render(i, mode)  # may raise: the caller reports a bad config
        else:
            self._cfg.render(i, mode, tasks)
        inst.mode = mode
        inst.tasks = tasks
        inst.failures = 0
        inst.restart_after = False
        inst.last_alert = None  # a new run: the previous run's alert is not this run's
        inst.state = "queued"
        return True

    def _stop_inst(self, inst: _Inst, now: float) -> bool:
        if inst.state in ("running", "hung"):
            self._write_stop(inst.index)
            inst.state = "stopping"
            inst.closing_since = now
            return True
        if inst.state in ("queued", "backoff", "booting"):
            inst.state = "stopped"
            return True
        return inst.state == "stopping"

    def request_stop_instance(self, i: int) -> bool:
        inst = self._get(i)
        inst.restart_after = False
        return self._stop_inst(inst, self._clock())

    def request_restart(self, i: int) -> bool:
        inst = self._get(i)
        if inst.state in ("idle", "stopped", "needs_human", "failed"):
            return self.request_start(i, inst.mode, inst.tasks)
        if self._stopping_all or self.aborted is not None:
            return False
        if not self._stop_inst(inst, self._clock()):
            return False
        if inst.state == "stopped":  # was queued/backoff: no process to wait for
            self._requeue(inst)
        else:
            inst.restart_after = True
        return True

    @staticmethod
    def _requeue(inst: _Inst) -> None:
        inst.restart_after = False
        inst.failures = 0
        inst.state = "queued"

    def clear_abort(self) -> None:
        """Lift the latched abort (RAM / disconnect storm / halt rate) so bots may be started again."""
        self.aborted = None
        self._halts.clear()
        self._disc.clear()
        self._last_ram_at = None
        if not self._shutdown:
            self._stopping_all = False

    def adopt(self, i: int, proc) -> None:
        """Take over a bot process found already running (started by an earlier panel)."""
        inst = self._get(i)
        inst.proc = proc
        inst.state = "running"
        inst.started_at = self._clock()

    def snapshot(self) -> list:
        now = self._clock()
        rows = []
        for i, x in sorted(self._insts.items()):
            live = x.state in ("running", "hung", "stopping")
            rows.append({"index": i, "state": x.state, "exp_per_min": x.exp if live else None,
                         "uptime_s": int(now - x.started_at) if live else 0,
                         "restarts": x.restarts, "last_alert": x.last_alert,
                         "last_exit": x.last_exit, "mode": x.mode})
        return rows

    # ---- launching -----------------------------------------------------------------------------------------
    def _launch_step(self, now: float) -> None:
        if now < self._next_launch_at:
            return
        due = [x for x in self._insts.values()
               if x.state == "backoff" and now >= x.next_start_at]
        if due:
            self.start_instance(min(due, key=lambda x: x.index).index)
            return
        used = sum(1 for x in self._insts.values() if x.state in _HOLDS_SLOT)
        if used >= (self._max_parallel or 1):
            return
        queued = [x for x in self._insts.values() if x.state == "queued"]
        if queued:
            self.start_instance(min(queued, key=lambda x: x.index).index)

    def start_instance(self, i: int) -> None:
        """Start (or restart) instance `i`. Refuses index 0 and anything not in the fleet."""
        self._cfg.check_allowed(i)
        inst = self._insts.get(i)
        if inst is None:
            raise FleetError("not_allowed")
        now = self._clock()
        if inst.state == "backoff":
            inst.restarts += 1
        self._next_launch_at = now + self._cfg.stagger_s
        self._unlink(self._cfg.stop_path(i))  # an old stop file would stop the new process at once
        self._unlink(self._cfg.paths.status_file(i))  # an old file must not look like a heartbeat
        inst.started_at = now
        inst.exp = None
        inst.seen_disc = 0
        if self._manager is None:
            self._spawn(inst, now)
            return
        try:
            if not self._manager.is_running(i):
                self._manager.launch(i)
        except FleetError:
            inst.last_alert = "driver_failure"
            self._schedule_restart(inst, now)
            return
        inst.state = "booting"
        inst.boot_deadline = now + self._cfg.boot_timeout_s
        inst.last_probe = now

    def _spawn(self, inst: _Inst, now: float) -> None:
        paths = self._cfg.paths
        i = inst.index
        argv = [*self._cfg.launch_prefix, self._python, "-m", "bot",
                "--config", paths.rel_bot_yaml(i),
                "--log-dir", paths.rel_logs_dir(i),
                "--capture-dir", paths.rel_captures_dir(i),
                "--stop-file", paths.rel_stop_file(i)]
        try:
            inst.proc = self._popen(argv, cwd=str(self._cfg.repo_root))
        except OSError:
            inst.last_alert = "driver_failure"
            self._schedule_restart(inst, now)
            return
        inst.state = "running"
        inst.started_at = now

    def _tick_booting(self, inst: _Inst, now: float) -> None:
        if now >= inst.boot_deadline:
            inst.last_alert = "driver_failure"
            self._schedule_restart(inst, now)
            return
        if now - inst.last_probe < BOOT_POLL_S:
            return
        inst.last_probe = now
        try:
            ready = self._manager.boot_ready(inst.index)
        except FleetError:
            ready = False
        if ready:
            self._spawn(inst, now)

    # ---- per-instance health -----------------------------------------------------------------------------------
    def _read_status(self, i: int):
        try:
            data = json.loads(self._cfg.paths.status_file(i).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _tick_running(self, inst: _Inst, now: float) -> None:
        code = inst.proc.poll()
        if code is not None:
            self._on_exit(inst, code, now)
            return
        data = self._read_status(inst.index)
        stamp = None
        if data is not None:
            exp = data.get("exp_per_min")
            inst.exp = exp if isinstance(exp, int) and not isinstance(exp, bool) else None
            la = data.get("last_alert")
            kind = la.get("kind") if isinstance(la, dict) else None
            if isinstance(kind, str) and _KIND_RE.fullmatch(kind):
                inst.last_alert = kind
            counters = data.get("counters")
            n = counters.get("disconnected", 0) if isinstance(counters, dict) else 0
            n = n if isinstance(n, int) and not isinstance(n, bool) else 0
            for _ in range(max(0, n - inst.seen_disc)):
                self._disc.append(now)
            inst.seen_disc = n
            try:
                stamp = datetime.fromisoformat(str(data.get("updated_at"))).timestamp()
            except ValueError:
                stamp = None
        interval = self._cfg.status_interval(inst.index)
        limit = STALE_FACTOR * interval
        if stamp is not None:
            stale = self._wall() - stamp > limit
        else:
            stale = now - inst.started_at > limit + START_GRACE_S
        if stale:
            inst.state = "hung"
            inst.closing_since = now
            inst.last_alert = "hung"
            self._write_stop(inst.index)

    def _tick_closing(self, inst: _Inst, now: float) -> None:
        hung = inst.state == "hung"
        code = inst.proc.poll() if inst.proc is not None else 0
        if code is None:
            limit = self._cfg.hung_grace_s if hung else self._cfg.stop_grace_s
            if now - inst.closing_since < limit:
                return
            inst.proc.kill()
            code = -9
        inst.last_exit = code
        inst.proc = None
        inst.exp = None
        if hung and not self._stopping_all:
            self._schedule_restart(inst, now)
        else:
            inst.state = "stopped"
            if inst.restart_after:
                self._requeue(inst)

    def _on_exit(self, inst: _Inst, code: int, now: float) -> None:
        inst.last_exit = code
        inst.proc = None
        inst.exp = None
        if self._stopping_all or code == 0:
            inst.state = "stopped"
        elif code == 1:
            inst.state = "needs_human"
            inst.last_alert = "halt"
            self._halts.append(now)
        elif code == 3:
            inst.state = "failed"
            inst.last_alert = "config_error"
        else:  # 2 = driver failure; any other code (crash, signal) is treated the same way
            inst.last_alert = "driver_failure"
            self._schedule_restart(inst, now)

    def _schedule_restart(self, inst: _Inst, now: float) -> None:
        if now - inst.started_at >= BACKOFF_RESET_S:
            inst.failures = 0
        inst.failures += 1
        delay = min(self._cfg.backoff_max_s,
                    self._cfg.backoff_min_s * 2 ** (inst.failures - 1))
        inst.next_start_at = now + delay
        inst.state = "backoff"
        inst.proc = None
        inst.exp = None

    # ---- abort conditions ---------------------------------------------------------------------------------------
    def _check_aborts(self, now: float) -> None:
        while self._halts and now - self._halts[0] > HALT_WINDOW_S:
            self._halts.popleft()
        if len(self._halts) > self._cfg.halt_rate_per_h:
            return self._abort("halt_rate", now)
        window = self._cfg.disconnect_storm_window_s
        while self._disc and now - self._disc[0] > window:
            self._disc.popleft()
        if len(self._disc) >= self._cfg.disconnect_storm_n:
            return self._abort("disconnect_storm", now)
        if not self.ram_disabled and (self._last_ram_at is None
                                      or now - self._last_ram_at >= RAM_CHECK_S):
            self._last_ram_at = now
            free = self._free_ram()
            if free is None:
                self.ram_disabled = True
                log.info("free RAM cannot be read: the RAM abort is disabled")
            elif free < self._cfg.min_free_ram_mb:
                return self._abort("low_ram", now)

    def _abort(self, kind: str, now: float) -> None:
        self.aborted = kind
        log.error("fleet abort: %s", kind)
        try:
            self._alert_fn(kind)
        except Exception as e:  # an alert sink must never break the stop
            log.warning("fleet alert failed (%s)", type(e).__name__)
        self._stop_all(now, latch=self._autostart)

    def _default_alert(self, kind: str) -> None:
        text = ABORT_TEXT.get(kind, "Fleet stopped")
        stamp = datetime.fromtimestamp(self._wall()).isoformat(timespec="seconds")
        self._cfg.paths.fleet_dir.mkdir(parents=True, exist_ok=True)
        with open(self._cfg.paths.alerts_log, "a", encoding="utf-8") as f:
            f.write(f"{stamp} fleet {kind} | {text}\n")

    # ---- fleet_status.json -------------------------------------------------------------------------------------------
    def _write_fleet_status(self, now: float) -> None:
        rows = []
        counts: dict = {}
        for i, x in sorted(self._insts.items()):
            live = x.state in ("running", "hung", "stopping")
            rows.append({"index": i, "state": x.state, "exp_per_min": x.exp if live else None,
                         "uptime_s": int(now - x.started_at) if live else 0,
                         "restarts": x.restarts, "last_alert": x.last_alert})
            counts[x.state] = counts.get(x.state, 0) + 1
        data = {"updated_at": datetime.fromtimestamp(self._wall()).isoformat(timespec="seconds"),
                "machine_id": self._cfg.machine_id, "aborted": self.aborted,
                "counts": counts, "instances": rows}
        dst = self._cfg.paths.fleet_status
        tmp = dst.with_name(dst.name + ".tmp")
        try:
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, dst)
        except OSError as e:
            if not self._status_failed:
                self._status_failed = True
                log.warning("fleet status not written (%s)", type(e).__name__)
