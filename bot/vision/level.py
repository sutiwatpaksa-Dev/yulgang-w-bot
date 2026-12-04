"""Character level from the HUD badge (the number under the portrait, top left).

Real 1600x900 frames only; the digits are found as bright blobs inside a fixed box and matched
to 12x16 glyphs cut from real frames (assets/level_digits). Anything not read with confidence is
None: the panel shows "—", never a guess. A HUD shifted sideways (a game left running while the
screen size was changed) is not found and reads None."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

DIGITS_DIR = Path(__file__).resolve().parents[2] / "assets" / "level_digits"
_ROI = (68, 100, 16, 60)  # y0, y1, x0, x1
_GLYPH = (12, 16)         # w, h
MAX_DIFF = 0.22           # mean pixel difference (0..1) above which a blob is not a digit

_glyphs: dict[int, np.ndarray] | None = None


def _load() -> dict[int, np.ndarray]:
    global _glyphs
    if _glyphs is None:
        out = {}
        for d in range(10):
            img = cv2.imdecode(np.fromfile(str(DIGITS_DIR / f"d{d}.png"), np.uint8),
                               cv2.IMREAD_GRAYSCALE)
            if img is None or img.shape != (_GLYPH[1], _GLYPH[0]):
                raise ValueError(f"missing or wrong-sized level glyph: d{d}.png")
            out[d] = img
        _glyphs = out
    return _glyphs


def _blobs(frame: np.ndarray) -> list[np.ndarray]:
    y0, y1, x0, x1 = _ROI
    gray = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    n, lab, st, _ = cv2.connectedComponentsWithStats(binary)
    found = []
    for j in range(1, n):
        x, y, w, h, area = st[j]
        if 11 <= h <= 17 and 2 <= y <= 7 and w <= 12 and area >= 25:
            mask = ((lab[y:y + h, x:x + w] == j) * 255).astype(np.uint8)
            found.append((x, cv2.resize(mask, _GLYPH, interpolation=cv2.INTER_AREA)))
    found.sort(key=lambda t: t[0])
    return [m for _, m in found]


def read_level(frame: np.ndarray | None) -> int | None:
    """1..99, or None when the badge is absent / dimmed beyond reading / not a clean 1-2 digits."""
    if frame is None or frame.ndim != 3 or frame.shape[:2] != (900, 1600):
        return None
    blobs = _blobs(frame)
    if not 1 <= len(blobs) <= 2:
        return None
    glyphs = _load()
    value = 0
    for blob in blobs:
        best, best_d = None, 1.0
        for digit, g in glyphs.items():
            diff = float(np.mean(np.abs(blob.astype(np.int16) - g.astype(np.int16)))) / 255.0
            if diff < best_d:
                best, best_d = digit, diff
        if best is None or best_d > MAX_DIFF:
            return None
        value = value * 10 + best
    return value if value >= 1 else None
