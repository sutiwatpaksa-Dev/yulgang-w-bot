"""Read the recommended DEF and our DEF on the personal-boss page (D27).

Two fixed number bands on the right-hand panel (the page layout never moves):
  * recommended DEF under the "DEF ที่แนะนำ" banner: dark grey digits on a light panel
    (gray < 110, band x 1200-1430, y 262-305);
  * our DEF under "DEF ขณะนี้": mid-green digits, darker than the EXP box's green
    (HSV (35,90,80)-(85,255,255), band x 1200-1430, y 348-392).
Glyphs are ~21-23 px high, so the EXP digit set (16-17 px) cannot be reused: the DEF set lives
in assets/templates/def_digits/ (canvas 18x28, built by tools/make_def_digit_templates.py).
The reading itself is the shared `exp_box.read_digits`.

LIMITATION (D27): only the digits seen in the one reference frame have a template (1, 4, 7, 8).
A number containing any other digit reads as None ("unsure"), and the bot then halts instead of
tapping. Add frames to tools/make_def_digit_templates.py to widen the set.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from bot.vision.exp_box import DigitSpec, read_digits
from bot.vision.frames import normalize_frame

DEF_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "templates" / "def_digits"
DEF_SPEC = DigitSpec(canvas_w=18, canvas_h=28, min_h=17, max_h=27, min_w=4, max_w=18,
                     min_area=40, max_gap=12, max_digits=5, accept_score=0.85,
                     accept_margin=0.05)

REC_BAND = (1200, 262, 1430, 305)  # x0, y0, x1, y1 (reference coordinates)
CUR_BAND = (1200, 348, 1430, 392)
REC_GRAY_MAX = 110
CUR_LO = (35, 90, 80)
CUR_HI = (85, 255, 255)


def load_def_templates(directory: str | Path = DEF_DIR) -> dict[int, np.ndarray]:
    """d<digit>.png -> {digit: 28x18 uint8 array (0/255)} for every digit that has a file."""
    out: dict[int, np.ndarray] = {}
    for d in range(10):
        p = Path(directory) / f"d{d}.png"
        if not p.is_file():
            continue
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None or img.shape != (DEF_SPEC.canvas_h, DEF_SPEC.canvas_w):
            raise ValueError(f"wrong-sized DEF digit template: {p}")
        out[d] = img
    if not out:
        raise ValueError(f"no DEF digit templates in {directory}")
    return out


_cache: dict[str, dict[int, np.ndarray]] = {}


def _default_glyphs() -> dict[int, np.ndarray]:
    key = str(DEF_DIR)
    if key not in _cache:
        _cache[key] = load_def_templates(DEF_DIR)
    return _cache[key]


def rec_mask(frame: np.ndarray) -> np.ndarray:
    """Ink mask (0/255) of the recommended-DEF band: dark digits on the light panel."""
    x0, y0, x1, y1 = REC_BAND
    gray = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    return (gray < REC_GRAY_MAX).astype(np.uint8) * 255


def cur_mask(frame: np.ndarray) -> np.ndarray:
    """Ink mask (0/255) of our-DEF band: green digits."""
    x0, y0, x1, y1 = CUR_BAND
    return cv2.inRange(cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV), CUR_LO, CUR_HI)


def read_def_box(frame: np.ndarray, glyphs: dict[int, np.ndarray] | None = None
                 ) -> tuple[int | None, int | None]:
    """(recommended DEF, our DEF) read from the boss page; a value is None if unsure."""
    glyphs = _default_glyphs() if glyphs is None else glyphs
    frame = normalize_frame(frame)
    rec = read_digits(rec_mask(frame), glyphs, DEF_SPEC)
    cur = read_digits(cur_mask(frame), glyphs, DEF_SPEC)
    return rec, cur


class DefStabilizer:
    """A value counts only after two consecutive equal readings (a digit can be caught mid-
    animation); the recommended and the current DEF are tracked separately."""

    def __init__(self) -> None:
        self._rec: int | None = None
        self._cur: int | None = None

    def reset(self) -> None:
        self._rec = self._cur = None

    def update(self, reading: tuple[int | None, int | None] | None
               ) -> tuple[int | None, int | None] | None:
        if reading is None:
            self.reset()
            return None
        rec = reading[0] if reading[0] == self._rec else None
        cur = reading[1] if reading[1] == self._cur else None
        self._rec, self._cur = reading
        return rec, cur
