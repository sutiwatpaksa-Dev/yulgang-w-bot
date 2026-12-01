"""Frame helpers: normalise to the reference resolution and detect change."""
from __future__ import annotations

from typing import Iterable

import cv2
import numpy as np

REFERENCE = (1600, 900)  # (width, height) every coordinate in the project refers to


def normalize_frame(frame: np.ndarray, reference: tuple[int, int] = REFERENCE) -> np.ndarray:
    """Resize to the reference resolution so templates/coordinates work on any screen size."""
    h, w = frame.shape[:2]
    if (w, h) == reference:
        return frame
    return cv2.resize(frame, reference, interpolation=cv2.INTER_AREA)


def frame_changed(a: np.ndarray, b: np.ndarray, min_mean_diff: float = 2.0,
                  ignore: Iterable[tuple[int, int, int, int]] = ()) -> bool:
    """True if the mean absolute pixel difference exceeds `min_mean_diff` (0-255 scale).

    `ignore` is a list of (x0, y0, x1, y1) reference-coordinate boxes to mask out, e.g. the
    in-game clock. Frames are compared downscaled so single-pixel noise does not count.
    """
    def small(f):
        g = cv2.cvtColor(normalize_frame(f), cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (400, 225), interpolation=cv2.INTER_AREA).astype(np.int16)

    diff = np.abs(small(a) - small(b))
    mask = np.ones(diff.shape, bool)
    for x0, y0, x1, y1 in ignore:
        mask[y0 // 4:-(-y1 // 4), x0 // 4:-(-x1 // 4)] = False
    if not mask.any():
        return False
    return float(diff[mask].mean()) > min_mean_diff
