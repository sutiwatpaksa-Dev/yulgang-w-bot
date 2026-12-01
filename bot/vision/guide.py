"""Find the game's tutorial guide bubble (pink "แตะ..." pill with an arrow).

The game points at the next thing to press with this bubble ("แตะวิชายุทธ์", "แตะเควสหลักต่อสิ").
Its text changes, so it is found by shape and colour, not by template: a solid pink pill about
160-215 px wide and 50-60 px high. Pink character art in cutscenes has a different aspect ratio
and is rejected (calibrated on real frames, 2026-11-30: hits only the 5 frames with a bubble).
"""
from __future__ import annotations

import cv2
import numpy as np

from bot.vision.frames import normalize_frame
from bot.vision.templates import Match

MIN_AREA = 5000
WIDTH = (140, 360)
HEIGHT = (40, 75)
ASPECT = (2.4, 5.5)
MIN_FILL = 0.7


def _pink_mask(frame: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    # pink straddles hue 0/179 in OpenCV's HSV
    mask = cv2.inRange(hsv, (165, 90, 200), (179, 220, 255)) | cv2.inRange(
        hsv, (0, 90, 200), (6, 220, 255))
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def find_guide_bubble(frame: np.ndarray) -> Match | None:
    """Centre (reference coordinates) of the largest guide bubble, or None."""
    contours, _ = cv2.findContours(_pink_mask(normalize_frame(frame)), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    best: Match | None = None
    best_area = 0.0
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        area = cv2.contourArea(c)
        if (area >= MIN_AREA and WIDTH[0] <= w <= WIDTH[1] and HEIGHT[0] <= h <= HEIGHT[1]
                and ASPECT[0] <= w / h <= ASPECT[1] and area / (w * h) >= MIN_FILL
                and area > best_area):
            best, best_area = Match(x + w // 2, y + h // 2, float(area / (w * h)), w, h), area
    return best
