"""Structured run log (docs/logging.md): one JSON object per line in `events.jsonl`.

Safety rules: a write NEVER raises into the bot (a failure is logged once to the normal logger);
every value is sanitised (strings cut to 300 chars, bytes never written, depth and item limits,
the home directory shown as "~"); images are never passed in. This module imports no cv2/numpy.
"""
from __future__ import annotations

import json
import logging
import math
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

log = logging.getLogger("bot.runlog")

MAX_STR = 300
MAX_DEPTH = 4
MAX_ITEMS = 50
MAX_LINE = 32 * 1024
RESERVED = ("t", "mono", "run", "kind")

try:
    _HOME = str(Path.home())
except Exception:  # pragma: no cover - no home directory at all
    _HOME = ""
_HOME_VARIANTS = tuple(sorted({v for v in (_HOME, _HOME.replace("\\", "/")) if len(v) > 1},
                              key=len, reverse=True))


def new_run_id(now: datetime | None = None) -> str:
    """UTC timestamp + 4 random hex chars, e.g. 20261203T101530Z-a1b2."""
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)


_USER_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]+Users[\\/]+|/mnt/[a-z]/Users/|/Users/|/home/)[^\\/\s'\"]+")


def _cut(text: str) -> str:
    for home in _HOME_VARIANTS:
        if home in text:
            text = text.replace(home, "~")
    if "Users" in text or "/home/" in text:
        text = _USER_PATH.sub("~", text)
    return text if len(text) <= MAX_STR else text[:MAX_STR - 3] + "..."


def _safe_repr(v) -> str:
    try:
        return _cut(repr(v))
    except Exception:
        return f"<unrepresentable {type(v).__name__}>"


def sanitize(v, depth: int = 0):
    """A JSON-safe, size-limited copy of `v`. Never raises."""
    try:
        if v is None or isinstance(v, (bool, int)):
            return v
        if isinstance(v, float):
            return v if math.isfinite(v) else _safe_repr(v)
        if isinstance(v, str):
            return _cut(v)
        if isinstance(v, (bytes, bytearray, memoryview)):
            return f"<bytes {len(v)}>"
        if isinstance(v, dict):
            if depth >= MAX_DEPTH:
                return _safe_repr(v)
            out = {}
            for i, (k, val) in enumerate(v.items()):
                if i >= MAX_ITEMS:
                    break
                out[_cut(k) if isinstance(k, str) else _safe_repr(k)] = sanitize(val, depth + 1)
            return out
        if isinstance(v, (list, tuple, set, frozenset)):
            if depth >= MAX_DEPTH:
                return _safe_repr(v)
            return [sanitize(x, depth + 1) for _, x in zip(range(MAX_ITEMS), v)]
        return _safe_repr(v)
    except Exception:
        return "<unrepresentable>"


class _Handler(RotatingFileHandler):
    """Rotation and locking come from the stdlib; a write error is reported, never raised."""
    on_error: Callable[[], None] | None = None

    def handleError(self, record):  # noqa: N802 (stdlib name)
        if self.on_error is not None:
            self.on_error()


class RunLog:
    enabled = True

    def __init__(self, path: str | Path, run_id: str, clock: Callable[[], float],
                 wall: Callable[[], float] = time.time, max_bytes: int = 5 * 1024 * 1024,
                 backups: int = 5):
        self._run, self._clock, self._wall = run_id, clock, wall
        self._start = clock()
        self._lock = threading.Lock()
        self._failed = False
        self._closed = False
        self._handler: _Handler | None = None
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            h = _Handler(str(p), maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
            h.setFormatter(logging.Formatter("%(message)s"))
            h.on_error = lambda: self._fail("write error")
            self._handler = h
        except Exception as e:
            self._fail(type(e).__name__)

    def _fail(self, what: str) -> None:
        if not self._failed:
            self._failed = True
            log.warning("run log unavailable (%s); continuing without it", what)

    def _stamp(self) -> str:
        return datetime.fromtimestamp(self._wall()).astimezone().isoformat(timespec="milliseconds")

    def event(self, kind: str, **fields) -> None:
        try:
            if self._handler is None or self._closed:
                return
            rec = {"t": self._stamp(), "mono": round(self._clock() - self._start, 3),
                   "run": self._run, "kind": sanitize(str(kind))}
            for k, v in fields.items():
                rec["f_" + k if k in RESERVED else k] = sanitize(v)
            line = json.dumps(rec, ensure_ascii=False, allow_nan=False)
            if len(line) > MAX_LINE:
                base = {k: rec[k] for k in RESERVED}
                base["truncated"] = True
                line = json.dumps(base)
            with self._lock:
                if self._closed:
                    return
                self._handler.handle(logging.LogRecord("bot.runlog", logging.INFO, "", 0,
                                                       line, None, None))
        except Exception as e:
            self._fail(type(e).__name__)

    def close(self) -> None:
        try:
            with self._lock:
                self._closed = True
                if self._handler is not None:
                    self._handler.close()
        except Exception:
            pass


class NullRunLog:
    """Same interface, writes nothing (runlog_enabled: false)."""
    enabled = False

    def event(self, kind: str, **fields) -> None:
        pass

    def close(self) -> None:
        pass
