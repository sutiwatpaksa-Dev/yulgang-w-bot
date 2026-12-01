"""Interruptible waiting: SIGINT/SIGTERM/SIGHUP or a stop file end every wait within ~0.5 s."""
from __future__ import annotations

import signal
import threading
import time
from pathlib import Path
from typing import Callable

POLL_S = 0.5


class Stopper:
    def __init__(self, stop_file: str | Path | None = None):
        self._event = threading.Event()
        self._stop_file = Path(stop_file) if stop_file else None

    @property
    def stopped(self) -> bool:
        if self._event.is_set():
            return True
        if self._stop_file is not None and self._stop_file.exists():
            self._event.set()
            return True
        return False

    def request_stop(self) -> None:
        self._event.set()

    def wait(self, seconds: float) -> bool:
        """Sleep up to `seconds`; returns True as soon as a stop is requested."""
        deadline = time.monotonic() + seconds
        while True:
            if self.stopped:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self._event.wait(min(POLL_S, remaining))

    def install_signals(self) -> Callable[[], None]:
        """Route SIGINT/SIGTERM/SIGHUP to a stop request. Returns a function restoring the old handlers."""
        old = {}
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            old[sig] = signal.signal(sig, lambda *_: self._event.set())

        def restore() -> None:
            for sig, handler in old.items():
                signal.signal(sig, handler)

        return restore
