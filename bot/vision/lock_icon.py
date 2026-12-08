"""Find the key of the game's own lock screen ("Drag Lock icon to unlock").

The key is the only saturated-blue object on that screen and keeps its colour while the rest of
the picture is dimmed (frame mean 3-14), so it is found by colour and shape, not by template:
independent of brightness and of the game language. Calibrated on the 2026-12-08 box-phone frames
(docs/box-lock-screen.md §4, §6.4): one 30x40 blob of ~780 px at (799, 495); 144 real frames gave
no other hit. A blue region that is large, split, or outside the middle of the screen is not it.
"""
from __future__ import annotations

import cv2
import numpy as np

from bot.vision.frames import normalize_frame
from bot.vision.templates import Match

ZONE = (650, 400, 950, 600)  # x0, y0, x1, y1 in reference (1600x900) coordinates
HSV_LOW = (100, 120, 150)
HSV_HIGH = (125, 255, 255)
AREA = (600, 1000)
WIDTH = (22, 42)
HEIGHT = (30, 52)
MIN_FILL = 0.45
MAX_OTHER_BLUE = 300  # blue pixels in the zone outside the key: more means sky / water / a gem, not the key


def find_lock_icon(frame: np.ndarray) -> Match | None:
    """Centre (reference coordinates) of the lock key, or None."""
    x0, y0, x1, y1 = ZONE
    roi = normalize_frame(frame)[y0:y1, x0:x1]
    mask = cv2.inRange(cv2.cvtColor(roi, cv2.COLOR_BGR2HSV), HSV_LOW, HSV_HIGH)
    n, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    total = int(np.count_nonzero(mask))
    hits = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if (AREA[0] <= area <= AREA[1] and WIDTH[0] <= w <= WIDTH[1]
                and HEIGHT[0] <= h <= HEIGHT[1] and area / (w * h) >= MIN_FILL):
            hits.append((i, x, y, w, h, area))
    if len(hits) != 1:
        return None
    i, x, y, w, h, area = hits[0]
    if total - area >= MAX_OTHER_BLUE:
        return None
    return Match(x0 + x + w // 2, y0 + y + h // 2, 1.0, w, h)
