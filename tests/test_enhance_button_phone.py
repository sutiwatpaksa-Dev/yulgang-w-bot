"""The "ตีบวก" (enhance) button after the 2026-12-10 game patch.

The patch added an "ตีบวกออโต้" button on the enhance page and pushed the "ตีบวก" button to the right:
the template is unchanged (still 0.99 on the new page) but the button moved from x~1070 (LDPlayer,
older layout) to x~1228, outside the old search region (x 950-1200), so the bot found no button
(captures `enhance_no_button` on box41 and box10, docs/worklog-2026-12-10.md). The search region has
to cover both positions."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.states.detector import Detector
from bot.states.types import State
from bot.vision.templates import TEMPLATE_SPECS, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "assets" / "templates"
PKG = "com.efun.aerxjhw.sea"
OLD_X, NEW_X, BUTTON_Y = 1070, 1228, 847  # button centre: older layout / after the patch
FRAME = ROOT / "tests" / "frames_phone" / "phone_enhance_updated_box41.png"


def _real_frame():
    if not FRAME.is_file():
        pytest.skip("real frame not present locally")
    return cv2.imdecode(np.fromfile(str(FRAME), np.uint8), 1)


def test_search_region_covers_the_old_and_the_new_button_position():
    x0, y0, x1, y1 = TEMPLATE_SPECS["enh_button"].roi
    half_w, half_h = 73 // 2, 38 // 2  # template size 73x38: the whole button must fit in the region
    for x in (OLD_X, NEW_X):
        assert x0 <= x - half_w and x + half_w <= x1, f"button at x={x} is not inside the search region"
    assert y0 <= BUTTON_Y - half_h and BUTTON_Y + half_h <= y1


def test_real_updated_enhance_page_finds_the_button():
    m = TemplateLibrary(TEMPLATES).find(_real_frame(), "enh_button")
    assert m is not None and abs(m.x - NEW_X) <= 6 and abs(m.y - BUTTON_Y) <= 6


def test_detector_gives_the_enhance_page_with_its_button():
    snap = Detector(TemplateLibrary(TEMPLATES), PKG).detect(_real_frame(), PKG)
    assert snap.state is State.ENHANCE_PAGE
    assert "enh_button" in snap.matches
