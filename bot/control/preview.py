"""Screen preview for the panel: a read-only `adb exec-out screencap -p`, downsized to a small JPEG.

Rate limited per instance, one capture in flight at a time. cv2 is imported lazily (WSL only) so this
module imports on Windows too.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger("bot.control")

PREVIEW_W, PREVIEW_H, JPEG_QUALITY = 480, 270, 70


def screencap_argv(adb_path: str, serial: str) -> list:
    return [adb_path, "-s", serial, "exec-out", "screencap", "-p"]


def default_encode(png: bytes) -> bytes:
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not an image")
    img = cv2.resize(img, (PREVIEW_W, PREVIEW_H), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise ValueError("encode failed")
    return jpg.tobytes()


class PreviewCache:
    def __init__(self, capture: Callable[[int], bytes], encode: Callable[[bytes], bytes] = default_encode,
                 clock: Callable[[], float] = time.monotonic, min_interval_s: float = 15.0):
        self._capture = capture
        self._encode = encode
        self._clock = clock
        self._min = min_interval_s
        self._busy = threading.Lock()
        self._guard = threading.Lock()
        self._last: dict = {}  # index -> (attempted_at, jpeg | None)
        self._failed_logged = False

    def get(self, i: int) -> bytes | None:
        with self._guard:
            entry = self._last.get(i)
            if entry is not None and self._clock() - entry[0] < self._min:
                return entry[1]
        if not self._busy.acquire(blocking=False):
            return entry[1] if entry else None  # one capture at a time
        try:
            jpg = entry[1] if entry else None
            try:
                jpg = self._encode(self._capture(i))
            except Exception as e:  # a broken capture keeps the last image; never raises
                if not self._failed_logged:
                    self._failed_logged = True
                    log.warning("preview capture failed (%s)", type(e).__name__)
            with self._guard:
                self._last[i] = (self._clock(), jpg)
            return jpg
        finally:
            self._busy.release()
