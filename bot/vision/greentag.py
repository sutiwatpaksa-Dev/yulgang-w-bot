"""Find the green "แนะนำ" (recommended) tags in the right-hand row list of the game's "บอท" page.

A solid green pill (~58x33 px) sitting on the top-right corner of a row; the row's "ไปเดี๋ยวนี้"
button is just below-left of it. Found by colour and shape in reference coordinates. Only
meaningful when the state already decided this is the bot page; the map list on the left (which
has its own small "แนะนำ" tag) is outside the search area on purpose.
"""
from __future__ import annotations

import cv2
import numpy as np

from bot.vision.frames import normalize_frame
from bot.vision.templates import Match

ZONE = (1100, 240, 1340, 700)   # x0, y0, x1, y1: the right-hand row list
WIDTH = (45, 80)
HEIGHT = (24, 42)
MIN_AREA = 500
MIN_FILL = 0.45   # the tag's white text leaves holes: the real tag measures 0.53


def find_recommended_tags(frame: np.ndarray) -> list[Match]:
    """Centres of the green tags inside the row list, top to bottom."""
    img = normalize_frame(frame)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (40, 120, 90), (85, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _lab, st, cen = cv2.connectedComponentsWithStats(mask)
    out: list[Match] = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        cx, cy = int(cen[i][0]), int(cen[i][1])
        if not (ZONE[0] <= cx <= ZONE[2] and ZONE[1] <= cy <= ZONE[3]):
            continue
        if (WIDTH[0] <= w <= WIDTH[1] and HEIGHT[0] <= h <= HEIGHT[1] and area >= MIN_AREA
                and area / (w * h) >= MIN_FILL):
            out.append(Match(cx, cy, float(area / (w * h)), w, h))
    return sorted(out, key=lambda m: m.y)
