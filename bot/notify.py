"""Local notifications (D31): events derived from what the bot already does, sent through
channels that never leave this machine (status file + alerts.log, Windows toast, sound).

Events are derived here from StepResult, so the policy and the executor stay untouched.
Safety rules: the text of an alert is FIXED per kind plus a state enum name and integers; it never
carries paths, screen text, account data or driver error text. (The policy's Halt reason may go to
alerts.log only.) A failing channel is counted and logged once; it never crashes the bot or blocks
the loop: toast/sound run on one daemon worker behind a bounded queue.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from bot.states.types import Capture, State, is_in_game
from bot.vision.quest_sig import changed_cells

log = logging.getLogger("bot.notify")

KINDS = ("halt", "driver_failure", "stopped", "disconnected", "maintenance", "back_online",
         "stalled", "no_progress", "no_signal", "state_stuck", "purchase_cue")
# always sent, whatever the toggles say
ALWAYS = frozenset({"halt", "driver_failure", "stopped"})
# never rate limited
COOLDOWN_EXEMPT = ALWAYS | {"back_online"}
# plain information, not a problem: a softer sound
INFO_KINDS = frozenset({"back_online", "stopped"})
_DISCONNECT_KINDS = frozenset({"disconnected", "maintenance", "back_online"})

PROGRESS_STATES = (State.FARMING, State.AUTO_MODE, State.IN_DUNGEON, State.IN_BOSS_FIGHT)
# progress watch (docs/progress-watch-design.md): these screens are signals / pause the count
SIGNAL_STATES = (State.IN_DUNGEON, State.IN_BOSS_FIGHT)
PAUSE_STATES = (State.CUTSCENE, State.CHAPTER_TITLE, State.LOADING, State.TAP_TO_CONTINUE)
HEALTHY_STATES = (State.FARMING, State.AUTO_MODE)  # stall detection only; back_online uses is_in_game
MAINT_STRIP = "disconnect_maint_406"
PURCHASE_CAPTURE = "promo_purchase"

QUEUE_SIZE = 50
PS_PATH = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "notify_toast.ps1"
HAND_CMD = "[System.Media.SystemSounds]::Hand.Play(); Start-Sleep -m 700"
ASTERISK_CMD = "[System.Media.SystemSounds]::Asterisk.Play(); Start-Sleep -m 700"
_PS_FLAGS = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden"]
_KIND_RE = re.compile(r"[a-z_]{1,24}")
_N_RE = re.compile(r"\d{0,7}")
_STATE_RE = re.compile(r"[A-Z_]{1,30}")

_TEXT = {
    "halt": "The bot halted",
    "driver_failure": "Emulator or driver failure",
    "stopped": "The bot stopped",
    "disconnected": "Disconnected from the game server",
    "maintenance": "Server maintenance (-406)",
    "back_online": "Back online",
    "stalled": "EXP per minute is 0 (seconds below)",
    "no_progress": "No farming progress (seconds below)",
    "no_signal": "No sign of progress: no EXP, dungeon or boss (seconds below)",
    "state_stuck": "Stuck on the same screen (seconds below)",
    "purchase_cue": "A real-money purchase page was seen (not touched)",
}


@dataclass(frozen=True)
class Event:
    kind: str
    n: int = 0  # a duration in seconds, or 0
    state: str = ""  # a State enum name
    detail: str = ""  # alerts.log ONLY (the policy's Halt reason); never toast/sound/status


class DropAlert(Exception):
    """Raised by a channel that refuses an alert (invalid arguments): counted as dropped."""


def public_text(event: Event) -> str:
    """The message of an alert: fixed text per kind + state name + integer. Never `detail`."""
    parts = [_TEXT.get(event.kind, "Bot alert")]
    if event.state and _STATE_RE.fullmatch(event.state):
        parts.append(f"state={event.state}")
    if event.n:
        parts.append(f"n={int(event.n)}")
    return " ".join(parts)


def default_run(*args, **kwargs):
    """The real subprocess runner (tests replace it, so no test can pop a toast or play a sound)."""
    return subprocess.run(*args, **kwargs)


# ---- deriving events ---------------------------------------------------------------------------

class EventDeriver:
    """Pure: StepResult -> events. Time comes from the injected clock."""

    def __init__(self, cfg, clock: Callable[[], float]):
        self._cfg = cfg
        self._clock = clock
        self._offline_since: float | None = None
        self._maint_sent = False
        self._zero_since: float | None = None
        self._stall_sent = False
        self._progress_at: float | None = None
        self._no_progress_sent = False
        self._dwell_state: State | None = None
        self._dwell_since = 0.0
        self._dwell_sent = False
        self._sig_last: float | None = None  # progress watch
        self._sig_idle = 0.0  # in-game seconds without a signal (pauses not counted)
        self._sig_sent = False
        self._quest_sig: bytes | None = None  # the last quest-panel signature that was readable

    @property
    def offline(self) -> bool:
        return self._offline_since is not None

    def observe(self, result) -> list[Event]:
        cfg = self._cfg
        now = self._clock()
        snap = result.snapshot
        state = snap.state
        out: list[Event] = []
        if self._progress_at is None:
            self._progress_at = now

        if state is State.DISCONNECTED:
            if self._offline_since is None:  # a new offline episode
                self._offline_since = now
                self._maint_sent = False
                self._zero_since, self._stall_sent = None, False
                out.append(Event("disconnected", state=state.name))
            if MAINT_STRIP in snap.matches and not self._maint_sent:
                self._maint_sent = True
                out.append(Event("maintenance", state=state.name))
        elif is_in_game(state) and self._offline_since is not None:  # D32: any in-game screen
            out.append(Event("back_online", n=int(now - self._offline_since), state=state.name))
            self._offline_since = None

        if state in HEALTHY_STATES and cfg.notify_stall_s > 0:
            value = snap.exp.exp_per_min if snap.exp is not None else None
            if value is not None:  # an unreadable value neither starts nor resets the timer
                if value > 0:
                    self._zero_since, self._stall_sent = None, False
                else:
                    if self._zero_since is None:
                        self._zero_since = now
                    if not self._stall_sent and now - self._zero_since >= cfg.notify_stall_s:
                        self._stall_sent = True
                        out.append(Event("stalled", n=int(now - self._zero_since),
                                         state=state.name))

        if state in PROGRESS_STATES:
            self._progress_at, self._no_progress_sent = now, False
        elif (cfg.notify_no_progress_s > 0 and self._offline_since is None
              and not self._no_progress_sent
              and now - self._progress_at >= cfg.notify_no_progress_s):
            self._no_progress_sent = True
            out.append(Event("no_progress", n=int(now - self._progress_at), state=state.name))

        # P1: the same screen for too long (POPUP_QUICKUSE, MOUNT_CHOICE, UNKNOWN, LOADING ...).
        # States that are meant to last (farming, dungeon, boss) never count; neither does an
        # offline episode (it has its own alerts).
        if state is not self._dwell_state:
            self._dwell_state, self._dwell_since, self._dwell_sent = state, now, False
        elif (cfg.notify_state_stuck_s > 0 and not self._dwell_sent
              and state not in PROGRESS_STATES and self._offline_since is None
              and now - self._dwell_since >= cfg.notify_state_stuck_s):
            self._dwell_sent = True
            out.append(Event("state_stuck", n=int(now - self._dwell_since), state=state.name))

        # P1 progress watch: counts the in-game time with no real signal, whatever the screen names
        # say (a wake <-> lock loop flips FARMING / AUTO_MODE and resets every state-based timer)
        last, self._sig_last = self._sig_last, now
        if cfg.notify_no_signal_s > 0:
            dt = 0.0 if last is None else max(0.0, now - last)
            value = snap.exp.exp_per_min if snap.exp is not None else None
            quest_moved = False
            if snap.quest_sig is not None:  # an unreadable panel neither signals nor resets
                quest_moved = changed_cells(self._quest_sig, snap.quest_sig) >= cfg.progress_quest_cells
                self._quest_sig = snap.quest_sig
            if state in SIGNAL_STATES or quest_moved or (value is not None and value > 0):
                self._sig_idle, self._sig_sent = 0.0, False
            elif is_in_game(state) and state not in PAUSE_STATES and self._offline_since is None:
                self._sig_idle += dt
                if not self._sig_sent and self._sig_idle >= cfg.notify_no_signal_s:
                    self._sig_sent = True
                    out.append(Event("no_signal", n=int(self._sig_idle), state=state.name))

        if any(isinstance(a, Capture) and a.reason == PURCHASE_CAPTURE for a in result.actions):
            out.append(Event("purchase_cue", state=state.name))
        return out


# ---- channels ----------------------------------------------------------------------------------

class AlertLogChannel:
    """logs/alerts.log, its own rotating file (1 MB x 3), one line per alert."""
    name = "alerts_log"
    threaded = False

    def __init__(self, path: str | Path):
        self.handler = RotatingFileHandler(str(path), maxBytes=1024 * 1024, backupCount=3,
                                           encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))

    def send(self, event: Event) -> None:
        line = f"{event.kind} | {public_text(event)}"
        if event.detail:  # the Halt reason: allowed in this local file only
            line += " | " + " ".join(event.detail.split())[:300]
        self.handler.handle(logging.LogRecord("bot.alerts", logging.INFO, "", 0, line, None, None))

    def close(self) -> None:
        self.handler.close()


class StatusFile:
    """logs/status.json: written tmp-then-replace every `interval` s, on every alert and at exit."""
    name = "status"
    threaded = False
    # D52: tap label -> optional task, so the panel can show what each task really pressed
    TASK_LABELS = {
        "quest_check": "side_quests", "quest_cat_exp_dungeon": "exp_dungeon", "quest_cat_socket_gem": "socket_gem",
        "rep_goto_gem": "socket_gem", "rep_goto_farm": "level_farm", "gem_scroll": "socket_gem", "enh_scroll": "enhance", "gem_row": "socket_gem", "gem_plus": "socket_gem", "gem_pick": "socket_gem", "gem_fuse": "socket_gem",
        "enh_row": "enhance", "enh_effect_confirm": "enhance", "enh_press": "enhance",
        "strong_button": "qi_upgrade", "strong_upgrade_row": "qi_upgrade",
        "qi_slot": "qi_upgrade", "qi_upgrade": "qi_upgrade", "qi_guide_cancel": "qi_upgrade", "qi_guide_view_back": "qi_upgrade",
        "rep_ready_button": "reputation", "rep_claim_button": "reputation",
        "rep_promote_button": "reputation",
        "red_dot_tab": "skills", "red_dot_tab_2": "skills", "red_dot_slot": "skills",
        "skill_train_button": "skills",
        "bot_go_now": "bot_page", "bot_open": "bot_page", "bounty_accept": "bounty", "bounty_go": "bounty", "boss_accept": "boss_challenge",
    }

    def __init__(self, path: str | Path, clock: Callable[[], float],
                 wall: Callable[[], float] = time.time, interval: float = 10.0,
                 counters: Callable[[], dict] | None = None):
        self._path = Path(path)
        self._clock, self._wall, self._interval = clock, wall, interval
        self._counters = counters or (lambda: {})
        self._start = clock()
        self._next: float | None = None
        self._state: str | None = None
        self._level: int | None = None
        self._online = True
        self._exp: int | None = None
        self._last_alert: dict | None = None
        self._exit: int | None = None
        self._failed = False
        self._tasks: dict[str, dict] = {}

    def set_counters(self, counters: Callable[[], dict]) -> None:
        self._counters = counters

    def observe(self, result, online: bool) -> None:
        snap = result.snapshot
        self._state = snap.state.name
        self._online = online
        self._exp = snap.exp.exp_per_min if snap.exp is not None else None
        for a in getattr(result, "actions", ()) or ():
            task = self.TASK_LABELS.get(getattr(a, "label", None))
            if task is not None:
                t = self._tasks.setdefault(task, {"taps": 0, "last": None})
                t["taps"] += 1
                t["last"] = self._stamp()
        if snap.level is not None:  # keep the last confident reading (the badge is hidden by dialogs)
            self._level = snap.level

    def maybe_write(self) -> None:
        now = self._clock()
        if self._next is None or now >= self._next:
            self._next = now + self._interval
            self.write()

    def send(self, event: Event) -> None:
        self._last_alert = {"kind": event.kind, "at": self._stamp()}
        self.write()

    def finish(self, code: int) -> None:
        self._exit = code
        self.write()

    def _stamp(self) -> str:
        return datetime.fromtimestamp(self._wall()).isoformat(timespec="seconds")

    def write(self) -> None:
        try:
            data = {"updated_at": self._stamp(), "state": self._state, "online": self._online,
                    "last_alert": self._last_alert, "counters": dict(self._counters()),
                    "exp_per_min": self._exp, "level": self._level, "tasks": self._tasks, "run_s": int(self._clock() - self._start),
                    "exit": self._exit}
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self._path)
        except Exception as e:  # a status file is never worth a crash
            if not self._failed:
                self._failed = True
                log.warning("status file not written (%s)", type(e).__name__)


class ToastChannel:
    """A Windows desktop toast through the fixed scripts/notify_toast.ps1: only the alert kind and
    an integer go over the command line, the script builds the text from its own table."""
    name = "toast"
    threaded = True

    def __init__(self, ps_path: str, script_winpath: str, timeout: float, run=None):
        self._ps, self._script, self._timeout = ps_path, script_winpath, timeout
        self._run = run

    def send(self, event: Event) -> None:
        n = str(event.n)
        if not _KIND_RE.fullmatch(event.kind) or not _N_RE.fullmatch(n):
            raise DropAlert(event.kind[:24])
        run = self._run or default_run
        run([self._ps, *_PS_FLAGS, "-File", self._script, event.kind, n],
            timeout=self._timeout, check=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class SoundChannel:
    """A system sound through a constant PowerShell command (nothing is interpolated)."""
    name = "sound"
    threaded = True

    def __init__(self, ps_path: str, timeout: float, run=None):
        self._ps, self._timeout, self._run = ps_path, timeout, run

    def send(self, event: Event) -> None:
        cmd = ASTERISK_CMD if event.kind in INFO_KINDS else HAND_CMD
        run = self._run or default_run
        run([self._ps, *_PS_FLAGS, "-Command", cmd], timeout=self._timeout, check=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _wsl_winpath(run, path: Path) -> str | None:
    try:
        r = run(["wslpath", "-w", str(path)], capture_output=True, text=True, timeout=10,
                check=False)
    except Exception:
        return None
    out = (getattr(r, "stdout", "") or "").strip()
    return out if getattr(r, "returncode", 1) == 0 and out and "\n" not in out else None


def build_channels(cfg, log_dir: str | Path, clock: Callable[[], float],
                   wall: Callable[[], float] = time.time, run=None, ps_path: str = PS_PATH,
                   script_path: str | Path | None = None):
    """-> (channels, status). The status file and alerts.log are always on; toast and sound are
    switched off with one log line when PowerShell (or wslpath) is not reachable."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    run = run or default_run
    status = StatusFile(log_dir / "status.json", clock, wall=wall,
                        interval=cfg.notify_status_interval_s)
    channels: list = [AlertLogChannel(log_dir / "alerts.log"), status]
    if cfg.notify_toast or cfg.notify_sound:
        if not os.path.exists(ps_path):
            log.info("notifications: PowerShell not found, toast and sound are disabled")
        else:
            if cfg.notify_toast:
                winpath = _wsl_winpath(run, Path(script_path or SCRIPT_PATH))
                if winpath is None:
                    log.info("notifications: toast disabled (wslpath failed)")
                else:
                    channels.append(ToastChannel(ps_path, winpath, cfg.notify_timeout_s, run=run))
            if cfg.notify_sound:
                channels.append(SoundChannel(ps_path, cfg.notify_timeout_s, run=run))
    return channels, status


# ---- the notifier --------------------------------------------------------------------------------

class Notifier:
    def __init__(self, channels, cfg, clock: Callable[[], float],
                 on_alert: Callable[[Event], None] | None = None):
        self._cfg = cfg
        self._clock = clock
        self._on_alert = on_alert  # mirror of every alert that passes the filters (run log)
        self._sync = [c for c in channels if not c.threaded]
        self._async = [c for c in channels if c.threaded]
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._counts: dict[str, int] = {}
        self._suppressed = self._dropped = self._errors = 0
        self._logged: set[str] = set()
        self._closed = False
        self.last_alert: tuple[str, float] | None = None
        self._q: queue.Queue = queue.Queue(QUEUE_SIZE)
        self._worker: threading.Thread | None = None
        if self._async:
            self._worker = threading.Thread(target=self._run, name="notify-worker", daemon=True)
            self._worker.start()

    # -- emit
    def _allowed(self, kind: str) -> bool:
        if kind in ALWAYS:
            return True
        if kind in _DISCONNECT_KINDS:
            return self._cfg.notify_disconnect
        if kind == "purchase_cue":
            return self._cfg.notify_purchase
        return True

    def emit(self, event: Event) -> None:
        try:
            self._emit(event)
        except Exception as e:  # never let an alert take the bot down
            log.warning("notification failed (%s)", type(e).__name__)

    def _emit(self, event: Event) -> None:
        if self._closed:
            return
        kind = event.kind
        now = self._clock()
        if not self._allowed(kind):
            self._suppressed += 1
            return
        cd = self._cfg.notify_cooldown_s
        if kind not in COOLDOWN_EXEMPT and cd > 0:
            last = self._last.get(kind)
            if last is not None and now - last < cd:
                self._suppressed += 1
                return
        self._last[kind] = now
        self._counts[kind] = self._counts.get(kind, 0) + 1
        self.last_alert = (kind, now)
        if self._on_alert is not None:
            try:
                self._on_alert(event)
            except Exception:
                pass
        for ch in self._sync:
            self._call(ch, event)
        for ch in self._async:
            try:
                self._q.put_nowait((ch, event))
            except queue.Full:
                with self._lock:
                    self._dropped += 1

    def _call(self, ch, event: Event) -> None:
        try:
            ch.send(event)
        except DropAlert:
            with self._lock:
                self._dropped += 1
        except Exception as e:
            with self._lock:
                self._errors += 1
                first = ch.name not in self._logged
                self._logged.add(ch.name)
            if first:  # the exception text may name a path: log its type only
                log.warning("notification channel %s failed (%s)", ch.name, type(e).__name__)

    def _run(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            self._call(*item)

    # -- shutdown / report
    def close(self, timeout: float | None = None) -> None:
        """Let queued toasts go out (at most `timeout` s), then close the channels."""
        if self._closed:
            return
        self._closed = True
        if self._worker is not None:
            try:
                self._q.put(None, timeout=max(0.01, timeout or 0.0))
            except queue.Full:
                pass
            self._worker.join(timeout)
        if self._worker is None or not self._worker.is_alive():
            for ch in self._sync:
                try:
                    getattr(ch, "close", lambda: None)()
                except Exception:
                    pass

    def summary(self) -> dict:
        with self._lock:
            return {"counts": dict(self._counts), "suppressed": self._suppressed,
                    "dropped": self._dropped, "channel_errors": self._errors}


# ---- the runner's single entry point ------------------------------------------------------------

class Monitor:
    """Feeds every step to the deriver and the status file; sends the final alert at exit."""

    def __init__(self, cfg, channels, status: StatusFile | None, clock: Callable[[], float],
                 on_alert: Callable[[Event], None] | None = None):
        self._cfg = cfg
        self._status = status
        self.deriver = EventDeriver(cfg, clock)
        self.notifier = Notifier(channels, cfg, clock, on_alert=on_alert)
        if status is not None:
            status.set_counters(lambda: self.notifier.summary()["counts"])
        self._warned = False

    def on_step(self, result) -> None:
        try:
            for ev in self.deriver.observe(result):
                self.notifier.emit(ev)
            if self._status is not None:
                self._status.observe(result, online=not self.deriver.offline)
                self._status.maybe_write()
        except Exception as e:
            if not self._warned:
                self._warned = True
                log.warning("notification step failed (%s)", type(e).__name__)

    def finish(self, kind: str, code: int, state: str = "", detail: str = "") -> None:
        """Always sends the final alert (halt / driver_failure / stopped), then flushes."""
        self.notifier.emit(Event(kind, state=state, detail=detail))
        if self._status is not None:
            self._status.finish(code)
        self.notifier.close(self._cfg.notify_exit_flush_s)
        log.info("alerts: %s", self.notifier.summary())
