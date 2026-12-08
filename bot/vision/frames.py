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


DIM_PEAK_MAX = 200   # a frame whose brightest pixels reach this is not dim: leave it alone
DIM_PEAK_MIN = 8     # below this it is a loading screen / fade: nothing to read, do not amplify noise
DIM_TARGET = 255     # the brightest content (the glyphs) is lifted to saturation: swept on real frames, 235 gave\n                     # auto_mode_title 0.79 (< 0.8), 255 gives 0.98-0.99 and reward close 1.00 (others <= 0.42)
DIM_GAIN_MAX = 20.0


def lift_dim(frame: np.ndarray) -> np.ndarray:
    """Brighten a frame the game has darkened (its "continuous mode", mean grey 3-14 of 255).

    The white-glyph masks of the templates need glyphs above ~200, which a dimmed picture never
    has. The gain comes from the 99.9th percentile of the brightest channel, so one bright pixel
    does not decide it; bright frames and near-black frames are returned unchanged (same object).
    The input is never modified."""
    peak = float(np.percentile(frame.max(axis=2)[::2, ::2], 99.99))
    if peak >= DIM_PEAK_MAX or peak < DIM_PEAK_MIN:
        return frame
    gain = min(DIM_TARGET / peak, DIM_GAIN_MAX)
    return np.clip(frame.astype(np.float32) * gain, 0, 255).astype(np.uint8)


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
