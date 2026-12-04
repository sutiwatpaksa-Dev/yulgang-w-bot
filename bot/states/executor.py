"""Executor: carries out the policy's Actions through the driver."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from bot.states.types import Action, Back, Capture, Halt, StartApp, StopApp, Swipe, Tap, Wait

KEYCODE_BACK = 4


class Executor:
    def __init__(self, driver, sleep: Callable[[float], None] = time.sleep,
                 capture_dir: str | Path = "captures",
                 clock: Callable[[], float] = time.time,
                 should_stop: Callable[[], bool] | None = None):
        self._should_stop = should_stop
        self._driver = driver
        self._sleep = sleep
        self._capture_dir = Path(capture_dir)
        self._clock = clock
        # optional observer (the run log): on_capture(reason, file_name); never breaks the executor
        self.on_capture: Callable[[str, str], None] | None = None

    def execute(self, actions: list[Action], frame: np.ndarray) -> str | None:
        """Run actions in order. Returns the halt reason if a Halt was reached, else None."""
        for action in actions:
            if self._should_stop is not None and self._should_stop():
                return None  # stop requested: don't run what is left (e.g. StartApp after a Wait)
            if isinstance(action, Tap):
                self._driver.tap(action.x, action.y)
            elif isinstance(action, Swipe):
                self._driver.swipe(action.x1, action.y1, action.x2, action.y2, action.duration_ms)
            elif isinstance(action, Back):
                self._driver.key_event(KEYCODE_BACK)
            elif isinstance(action, StartApp):
                self._driver.start_app()
            elif isinstance(action, StopApp):
                self._driver.stop_app()
            elif isinstance(action, Wait):
                self._sleep(action.seconds)
            elif isinstance(action, Capture):
                self._capture(frame, action.reason)
            elif isinstance(action, Halt):
                return action.reason
            else:  # pragma: no cover - guards against a new Action type without a handler
                raise TypeError(f"unhandled action: {action!r}")
        return None

    def _capture(self, frame: np.ndarray, reason: str) -> Path:
        """Save the frame to captures/ (git-ignored) so unfamiliar screens can be reviewed."""
        safe = re.sub(r"[^A-Za-z0-9]+", "_", reason).strip("_")[:40] or "capture"
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(self._clock()))
        self._capture_dir.mkdir(parents=True, exist_ok=True)
        path = self._capture_dir / f"{stamp}_{safe}.png"
        n = 2
        while path.exists():
            path = self._capture_dir / f"{stamp}_{safe}_{n}.png"
            n += 1
        path.write_bytes(cv2.imencode(".png", frame)[1].tobytes())
        if self.on_capture is not None:
            try:
                self.on_capture(reason, path.name)
            except Exception:
                pass
        return path
