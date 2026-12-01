"""Run statistics (F6): counters per hour and in total, plus seconds spent per state."""
from __future__ import annotations

import logging
from typing import Callable

from bot.states.types import State, StopApp, Tap

log = logging.getLogger("bot.stats")

FLUSH_S = 3600.0
# Tap labels (see ui_points / policy) that dismiss a popup or close a window.
DISMISS_LABELS = frozenset({
    "announcement_close", "quickuse_close", "event_popup_close",
    "quest_detail_close", "map_close",
})
_COUNTERS = ("deaths", "popups", "restarts", "load_fails", "guide_taps", "halts")


def _zero() -> dict[str, int]:
    return {k: 0 for k in _COUNTERS}


class Stats:
    def __init__(self, clock: Callable[[], float]):
        self._clock = clock
        self._start = clock()
        self._last_t: float | None = None
        self._prev: State | None = None
        self._hour_no = 0
        self._next_flush = self._start + FLUSH_S
        self._hour = _zero()
        self._total = _zero()
        self._seconds_hour: dict[str, float] = {}
        self._seconds_total: dict[str, float] = {}

    def _count(self, key: str, n: int = 1) -> None:
        self._hour[key] += n
        self._total[key] += n

    def observe(self, result) -> None:
        now = self._clock()
        if self._prev is not None and self._last_t is not None:
            dt = max(0.0, now - self._last_t)
            name = self._prev.name
            self._seconds_hour[name] = self._seconds_hour.get(name, 0.0) + dt
            self._seconds_total[name] = self._seconds_total.get(name, 0.0) + dt
        state = result.snapshot.state
        entered = state is not self._prev
        if entered and state is State.DEAD:
            self._count("deaths")
        if entered and state is State.LOAD_FAILED:
            self._count("load_fails")
        taps = [a for a in result.actions if isinstance(a, Tap)]
        self._count("popups", sum(1 for t in taps if t.label in DISMISS_LABELS))
        self._count("restarts", sum(1 for a in result.actions if isinstance(a, StopApp)))
        if state is State.GUIDE_HINT and taps:
            self._count("guide_taps")
        if result.halt:
            self._count("halts")
        self._prev = state
        self._last_t = now

    def maybe_flush(self) -> None:
        now = self._clock()
        if now < self._next_flush:
            return
        self._hour_no += 1
        self._next_flush += FLUSH_S
        log.info("STATS hour=%d %s", self._hour_no,
                 {**self._hour, "seconds": {k: round(v, 1) for k, v in self._seconds_hour.items()}})
        self._hour = _zero()
        self._seconds_hour = {}

    def summary(self) -> dict:
        return {**self._total, "seconds": {k: round(v, 1) for k, v in self._seconds_total.items()}}
