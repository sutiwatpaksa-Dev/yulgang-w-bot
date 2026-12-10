"""ControlService: the panel's brain between the web layer and the FleetOrchestrator.

* preflight() is a pure function: every reason a command is refused, as a short code.
* The web threads only call submit() (puts a command on a queue) and state() (a dict built under a
  lock). The orchestrator thread calls drain(): it executes the commands and rebuilds the state.
* sample() reads RAM (30 s), emulators (10 s) and /proc (5 s). It runs in a background thread.
Nothing here touches the game: it starts and stops bot processes through the orchestrator only.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from datetime import datetime
from typing import Callable

from bot.classes import VERIFIED_CLASSES, task_allowed_for_class
from bot.config import CHAR_CLASSES, TASKS, ConfigError, default_tasks
from bot.control import addscreen, files
from bot.fleet.errors import FleetConfigError, FleetError

log = logging.getLogger("bot.control")

RAM_EVERY_S = 30.0
EMU_EVERY_S = 10.0
PROC_EVERY_S = 5.0
ALERTS_SHOWN = 30
LOG_MAX_LINES = 200
STARTABLE = frozenset({"idle", "stopped", "needs_human", "failed"})
STOPPABLE = frozenset({"running", "hung", "queued", "backoff", "booting"})
LIVE = frozenset({"running", "hung"})
ACTIONS = ("start", "stop", "restart", "stop_all", "start_all", "clear_abort")
WARN_WINDOW_S = 15 * 60
CRITICAL_STATES = frozenset({"needs_human", "failed", "hung"})
CRITICAL_ALERTS = frozenset({"halt", "driver_failure"})
WARN_ALERTS = frozenset({"no_signal", "stalled", "no_progress", "state_stuck", "disconnected", "maintenance"})
CONFLICT = {0: 1, 1: 0}  # 1 is a clone of the main account (0): never both


def preflight(i, cmd: dict, view: dict) -> str | None:
    """None when the command may go ahead, else a reason code."""
    action = cmd.get("action")
    if not isinstance(i, int) or isinstance(i, bool) or i not in view["allowed"]:
        return "not_allowed"
    state = view["states"].get(i)
    if action == "stop":
        return None if state in STOPPABLE else "not_running"
    if action not in ("start", "restart"):
        return "bad_request"
    if i == 0 and cmd.get("confirm_main") is not True:
        return "main_not_confirmed"
    if view.get("aborted"):
        return "aborted"
    live_restart = action == "restart" and state in LIVE
    if not live_restart and state not in STARTABLE:
        return "busy"
    mode = cmd.get("mode")
    if mode is not None:
        if (not isinstance(mode, str) or mode == "sell"
                or mode not in view["modes"].get(i, ())):
            return "bad_mode"
        if live_restart and mode != view["current_mode"].get(i):
            return "busy"  # the mode can only change while the bot is stopped
    tasks = cmd.get("tasks")
    if tasks is not None:
        if (not isinstance(tasks, dict) or live_restart
                or any(k not in TASKS or not isinstance(v, bool) for k, v in tasks.items())):
            return "bad_tasks"  # unknown name / not a bool / changing it needs a stopped bot
    emus = view.get("emulators")
    if emus is not None and not emus.get(i, False):
        return "emulator_not_running"
    if live_restart:
        return None
    other = CONFLICT.get(i)
    if other is not None and emus is not None and emus.get(other, False):
        return "conflict_running"
    if view.get("foreign"):
        return "foreign_bot"
    free = view.get("free_ram_mb")
    if free is not None and free < view["start_min_free_ram_mb"]:
        return "low_ram"
    return None


def classify_problem(row: dict, newest_alert: dict | None, now_wall: float) -> dict | None:
    """Per-screen problem for the "needs a look" bar (docs/panel-overview-design.md §3).

    critical: the bot needs a human (state or last alert); warn: recent trouble the bot may recover from.
    `newest_alert` is the newest alerts.log entry of this screen; only that one counts (a later
    back_online clears an earlier disconnect)."""
    state = row["state"]
    if state in CRITICAL_STATES:
        return {"level": "critical", "kind": state, "text": state}
    if row.get("last_alert") in CRITICAL_ALERTS:
        return {"level": "critical", "kind": row["last_alert"], "text": row["last_alert"]}
    if newest_alert is not None and newest_alert.get("kind") in WARN_ALERTS:
        try:
            age = now_wall - datetime.strptime(newest_alert["at"][:19], "%Y-%m-%d %H:%M:%S").timestamp()
        except (ValueError, KeyError):
            age = None
        if age is not None and age <= WARN_WINDOW_S:
            return {"level": "warn", "kind": newest_alert["kind"], "text": newest_alert.get("text", "")}
    if state == "backoff":
        return {"level": "warn", "kind": "backoff", "text": "backoff"}
    return None


class ControlService:
    def __init__(self, cfg, orch, *, free_ram: Callable[[], int | None],
                 emu_reader: Callable[[], dict], proc_scanner: Callable[[], list],
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 adb_devices: Callable[[], set] | None = None):
        self._cfg = cfg
        self._orch = orch
        self._free_ram = free_ram
        self._emu_reader = emu_reader
        self._scan = proc_scanner
        self._adb_devices = adb_devices or (lambda: (_ for _ in ()).throw(RuntimeError("no adb")))
        self._clock = clock
        self._wall = wall
        self._lock = threading.RLock()
        self._queue: deque = deque()
        self._pending: set = set()
        self._ram: int | None = None
        self._emus: dict | None = None
        self._procs: list = []
        self._alerts: list = []
        self._due = {"ram": None, "emu": None, "proc": None}
        self._notes: dict = {}
        self._start_all: dict | None = None
        self._snap: list = orch.snapshot()
        self._aborted = None
        self._statuses: dict = {}
        self._summaries: dict = {}
        self._sum_cache: dict = {}  # index -> ((mtime_ns, size), summary)
        self._state: dict = {}
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._build()

    # ---- read side (web threads) -------------------------------------------------------------------
    def state(self) -> dict:
        with self._lock:
            return self._state

    def is_allowed(self, i) -> bool:
        return self._cfg.is_allowed(i)

    def cached_free_ram(self) -> int | None:
        with self._lock:
            return self._ram

    def log_tail(self, i: int, n: int) -> list:
        n = max(1, min(int(n), LOG_MAX_LINES))
        return files.tail_lines(self._cfg.paths.logs_dir(self._cfg.check_allowed(i)) / "bot.log", n)

    def capture_path(self, i: int):
        return files.latest_capture(self._cfg.paths.captures_dir(self._cfg.check_allowed(i)))

    def _class_fields(self, i: int, st: dict) -> dict:
        """D58: the class the bot read from the game wins over the one the config declares.
        class_source: "read" | "declared" | None; class_mismatch: both known and different."""
        declared = self._cfg.declared_class(i) if hasattr(self._cfg, "declared_class") else None
        read = st.get("char_class") if isinstance(st.get("char_class"), str) else None
        if read is not None and read not in CHAR_CLASSES:
            read = None  # an odd value in a file is "unknown", never shown
        cls = read or declared
        return {"char_class": cls, "class_source": "read" if read else ("declared" if declared else None),
                "class_mismatch": bool(read and declared and read != declared),
                # D58: class-dependent tasks the bot skips for this class (None while the class is unknown)
                "class_blocked": (None if cls is None else
                                  [t for t in VERIFIED_CLASSES if not task_allowed_for_class(t, cls)])}

    def add_options(self) -> dict:
        return addscreen.options(self._cfg, self._adb_devices)

    def add_screen(self, body) -> tuple:
        """Write a new box phone into the control yaml (takes effect after a panel restart)."""
        with self._lock:
            return addscreen.add_screen(self._cfg, self._adb_devices, body)

    # ---- commands --------------------------------------------------------------------------------------
    def submit(self, cmd) -> tuple:
        """-> (ok, reason). Accepted commands run on the orchestrator thread (drain)."""
        if not isinstance(cmd, dict) or cmd.get("action") not in ACTIONS:
            return False, "bad_request"
        action = cmd["action"]
        i = cmd.get("index")
        with self._lock:
            if action == "start_all" and self._aborted:
                return False, "aborted"
            if action in ("start", "stop", "restart"):
                if isinstance(i, int) and i in self._pending:
                    return False, "busy"
                reason = preflight(i, cmd, self._view())
                if reason is not None:
                    return False, reason
                self._pending.add(i)
            self._queue.append({"action": action, "index": i, "mode": cmd.get("mode"), "tasks": cmd.get("tasks"),
                                "confirm_main": cmd.get("confirm_main") is True})
        return True, None

    def drain(self) -> None:
        """Orchestrator thread, once per tick: run queued commands, then rebuild the state."""
        while True:
            with self._lock:
                if not self._queue:
                    break
                cmd = self._queue.popleft()
            self._execute(cmd)
        snap = self._orch.snapshot()
        statuses = {}
        for row in snap:
            if row["state"] in ("running", "hung", "stopping"):
                statuses[row["index"]] = files.read_status(self._cfg.paths.status_file(row["index"]))
        summaries = {row["index"]: self._read_summary(row["index"]) for row in snap}
        with self._lock:
            self._pending.clear()
            self._snap = snap
            self._aborted = self._orch.aborted
            self._statuses = statuses
            self._summaries = summaries
            self._build()

    def _read_summary(self, i: int):
        """run-summary.json of instance i (docs/logging.md), re-read only when the file changed."""
        try:
            path = self._cfg.paths.logs_dir(i) / "run-summary.json"
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size)
            cached = self._sum_cache.get(i)
            if cached is not None and cached[0] == sig:
                return cached[1]
            summary = files.read_summary(path)
            self._sum_cache[i] = (sig, summary)
            return summary
        except Exception:  # missing file or anything odd: the panel simply shows no summary
            self._sum_cache.pop(i, None)
            return None

    def _execute(self, cmd: dict) -> None:
        action, i = cmd["action"], cmd["index"]
        try:
            if action == "start":
                self._notes.pop(i, None)
                if cmd.get("tasks") is None:
                    self._orch.request_start(i, cmd["mode"])
                else:
                    self._orch.request_start(i, cmd["mode"], cmd["tasks"])
            elif action == "stop":
                self._orch.request_stop_instance(i)
            elif action == "restart":
                self._notes.pop(i, None)
                self._orch.request_restart(i)
            elif action == "stop_all":
                for j in self._cfg.active:
                    if self._cfg.is_allowed(j):
                        self._orch.request_stop_instance(j)
            elif action == "start_all":
                self._start_all_screens()
            elif action == "clear_abort":
                self._orch.clear_abort()
        except (FleetConfigError, ConfigError):
            self._notes[i] = "bad_config"
            log.warning("could not start an instance: its bot config is invalid")
        except FleetError as e:
            log.warning("command refused by the orchestrator (%s)", e.kind)

    def _start_all_screens(self) -> None:
        """Queue every screen that may start now, each through the same preflight as its own Start
        button. Instance 0 (the main account) is never started in bulk. The orchestrator's own
        stagger_s / max_parallel spread the actual launches."""
        with self._lock:
            view = self._view()
        started, skipped = 0, {}
        for j in self._cfg.active:
            if j == 0 or not self._cfg.is_allowed(j):
                continue
            reason = preflight(j, {"action": "start"}, view)
            if reason is None:
                try:
                    self._notes.pop(j, None)
                    self._orch.request_start(j, None)
                    started += 1
                    continue
                except (FleetConfigError, ConfigError):
                    self._notes[j] = "bad_config"
                    reason = "bad_config"
                except FleetError as e:
                    reason = e.kind
            skipped[reason] = skipped.get(reason, 0) + 1
        self._start_all = {"started": started, "skipped": skipped}

    # ---- sampling (background thread) --------------------------------------------------------------------
    def sample(self) -> None:
        now = self._clock()
        changed = False
        if self._is_due("ram", now, RAM_EVERY_S):
            ram = self._safe(self._free_ram, None)
            with self._lock:
                self._ram = ram
            changed = True
        if self._is_due("emu", now, EMU_EVERY_S):
            emus = self._safe(self._emu_reader, None)
            with self._lock:
                self._emus = emus if isinstance(emus, dict) else None
            changed = True
        if self._is_due("proc", now, PROC_EVERY_S):
            procs = self._safe(self._scan, [])
            alerts = files.merged_alerts(self._alert_sources(), ALERTS_SHOWN)
            with self._lock:
                self._procs = procs
                self._alerts = alerts
            changed = True
        if changed:
            with self._lock:
                self._build()

    def _is_due(self, key: str, now: float, every: float) -> bool:
        last = self._due[key]
        if last is not None and now - last < every:
            return False
        self._due[key] = now
        return True

    @staticmethod
    def _safe(fn, default):
        try:
            return fn()
        except Exception as e:  # a broken probe must never stop the panel
            log.debug("probe failed (%s)", type(e).__name__)
            return default

    def _alert_sources(self) -> list:
        src = [(s.label, self._cfg.paths.logs_dir(s.index) / "alerts.log") for s in self._cfg.specs]
        src.append(("fleet", self._cfg.paths.alerts_log))
        return src

    def start(self) -> None:
        """Run sample() every second in a daemon thread."""
        if self._thread is not None:
            return

        def loop():
            while not self._stop_evt.wait(1.0):
                self.sample()

        self._thread = threading.Thread(target=loop, name="control-sampler", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(2.0)

    # ---- state building (lock held) ---------------------------------------------------------------------------
    def _foreign(self, states: dict) -> bool:
        for p in self._procs:
            if p.kind in ("foreign", "fleet_cli"):
                return True
            if p.kind == "control" and (p.index not in states or states[p.index] == "idle"):
                return True
        return False

    def _view(self, confirm_main: bool = False) -> dict:
        states = {r["index"]: r["state"] for r in self._snap}
        return {"allowed": [i for i in self._cfg.active if self._cfg.is_allowed(i)],
                "states": states,
                "modes": {s.index: s.modes for s in self._cfg.specs},
                "current_mode": {r["index"]: r["mode"] or self._cfg.spec(r["index"]).default_mode
                                 for r in self._snap},
                "aborted": self._aborted, "emulators": self._emus,
                "foreign": self._foreign(states), "free_ram_mb": self._ram,
                "start_min_free_ram_mb": self._cfg.start_min_free_ram_mb}

    def _build(self) -> None:
        view = self._view()
        rows, counts = [], {}
        for r in self._snap:
            i = r["index"]
            spec = self._cfg.spec(i)
            st = self._statuses.get(i) or {}
            counts[r["state"]] = counts.get(r["state"], 0) + 1
            can = {}
            for action in ("start", "stop", "restart"):
                can[action] = preflight(i, {"action": action, "confirm_main": True}, view)
            rows.append({
                "index": i, "label": spec.label, "is_main": i == 0, "state": r["state"],
                "mode": r["mode"] or spec.default_mode, "modes": list(spec.modes),
                "restarts": r["restarts"], "last_exit": r["last_exit"],
                "last_alert": r["last_alert"], "exp_per_min": r["exp_per_min"],
                "uptime_s": r["uptime_s"],
                "game_state": st.get("state") if isinstance(st.get("state"), str) else None,
                "level": (st.get("level") if isinstance(st.get("level"), int)
                          and not isinstance(st.get("level"), bool) else None),
                "task_names": list(TASKS), "task_defaults": {m: default_tasks(m) for m in spec.modes},
                "tasks_used": st.get("tasks") if isinstance(st.get("tasks"), dict) else {},
                "online": st.get("online") if isinstance(st.get("online"), bool) else None,
                "emulator": (bool(self._emus.get(i, False)) if self._emus is not None else None),
                **self._class_fields(i, st),
                "note": self._notes.get(i), "can": can,
                "summary": self._summaries.get(i)})
        newest = {}
        for a in self._alerts:  # newest first: the first one seen per source wins
            newest.setdefault(a.get("source"), a)
        now_wall = self._wall()
        for row in rows:
            row["problem"] = classify_problem(row, newest.get(row["label"]), now_wall)
        warnings = []
        if self._ram is None:
            warnings.append("ram_unreadable")
        if self._emus is None:
            warnings.append("emulators_unreadable")
        self._state = {
            "machine_id": self._cfg.machine_id,
            "updated_at": datetime.fromtimestamp(self._wall()).isoformat(timespec="seconds"),
            "free_ram_mb": self._ram, "abort_ram_mb": self._cfg.min_free_ram_mb,
            "aborted": self._aborted, "foreign": view["foreign"],
            "fleet_cli": any(p.kind == "fleet_cli" for p in self._procs),
            "warnings": warnings, "start_all": self._start_all, "counts": counts, "instances": rows,
            "alerts": list(self._alerts)}
