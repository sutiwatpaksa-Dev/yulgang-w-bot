"""Find the game's red notification dots ("something to press here") on a full-screen page.

The skills page marks what to press next with a small solid red circle on the corner of a tab or
a skill slot. Found by colour and shape (filled circle, ~16-28 px across), in reference
coordinates. Only meaningful inside a page whose state already decided it is the skills page.
"""
from __future__ import annotations

import cv2
import numpy as np

from bot.vision.frames import normalize_frame
from bot.vision.templates import Match

DIAMETER = (14, 30)
MIN_FILL = 0.65     # area / bounding box: a disc is ~0.785


def _red_mask(frame: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 150, 170), (8, 255, 255)) | cv2.inRange(
        hsv, (172, 150, 170), (179, 255, 255))
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))


TAB_ZONE = (330, 150, 520, 235)      # the "ซัพพอร์ต" tab's corner (x0, y0, x1, y1)
LIST_ZONE = (480, 236, 1000, 810)    # skill slots; the side tab (x < 250) and the HUD are excluded


def classify_skill_dots(dots: list[Match]) -> dict[str, Match]:
    """Keep only the dots the skills-page script may follow: the tab dots and the slot list's.
    Two tab dots (the selected "วรยุทธ์" tab keeps its dot while "ซัพพอร์ต" has one too) are
    reported as red_dot_tab (left) and red_dot_tab_2 (right): the quest wants the right one."""
    tabs = sorted((m for m in dots if TAB_ZONE[0] <= m.x <= TAB_ZONE[2]
                   and TAB_ZONE[1] <= m.y <= TAB_ZONE[3]), key=lambda m: m.x)
    out: dict[str, Match] = {}
    if tabs:
        out["red_dot_tab"] = tabs[0]
        if len(tabs) > 1 and tabs[-1].x - tabs[0].x >= 80:
            out["red_dot_tab_2"] = tabs[-1]
    for m in dots:
        if (LIST_ZONE[0] <= m.x <= LIST_ZONE[2] and LIST_ZONE[1] <= m.y <= LIST_ZONE[3]
                and "red_dot_slot" not in out):
            out["red_dot_slot"] = m
    return out


QI_SLOT_ZONE = (250, 190, 1000, 730)   # the "ปราณ" page's slot grid (dots sit on each slot's top-right)
QI_BUTTON_ZONE = (1330, 730, 1450, 790)  # the "อัปเกรด" button's corner


def classify_qi_dots(dots: list[Match]) -> dict[str, Match]:
    """"ปราณ" page: qi_slot_0..n = slot dots (top-to-bottom, left-to-right), qi_upgrade_dot = the
    upgrade button's dot (it vanishes when the points cannot pay the next upgrade)."""
    out: dict[str, Match] = {}
    i = 0
    for m in dots:
        if QI_BUTTON_ZONE[0] <= m.x <= QI_BUTTON_ZONE[2] and QI_BUTTON_ZONE[1] <= m.y <= QI_BUTTON_ZONE[3]:
            out["qi_upgrade_dot"] = m
        elif QI_SLOT_ZONE[0] <= m.x <= QI_SLOT_ZONE[2] and QI_SLOT_ZONE[1] <= m.y <= QI_SLOT_ZONE[3]:
            out[f"qi_slot_{i}"] = m
            i += 1
    return out


def find_red_dots(frame: np.ndarray) -> list[Match]:
    """Centres of every red disc, top-to-bottom then left-to-right."""
    contours, _ = cv2.findContours(_red_mask(normalize_frame(frame)), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    out: list[Match] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        area = cv2.contourArea(c)
        if (DIAMETER[0] <= w <= DIAMETER[1] and DIAMETER[0] <= h <= DIAMETER[1]
                and 0.75 <= w / h <= 1.33 and area / (w * h) >= MIN_FILL):
            out.append(Match(x + w // 2, y + h // 2, float(area / (w * h)), w, h))
    return sorted(out, key=lambda m: (m.y, m.x))
