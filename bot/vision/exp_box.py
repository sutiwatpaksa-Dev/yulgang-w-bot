"""Read the "EXP x / นาที, ดาเมจ y / วินาที" box (D25): EXP per minute and damage per second.

The box shows on the HUD while fighting / in the game's continuous mode / in the EXP dungeon.
It moves (EXP row y 594-615, label x 725-790 depending on the number's width), so it is found
by its white "EXP" label (template `exp_label`) and the digits are read relative to it. The
digits are bright green, glyphs 10-12 px wide ("1" 6-7), 16-17 px high, and are recognised by
template matching of each connected component against ten digit templates
(assets/templates/digits/d0..d9.png, built by tools/make_digit_templates.py).

Everything is conservative: any glyph that is not clearly one digit makes the whole number
None ("unsure"), never a guess. The Detector additionally accepts a value only after two
consecutive equal readings (`ExpStabilizer`).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from bot.vision.frames import normalize_frame
from bot.vision.templates import Match

LABEL = "exp_label"
LABEL_HALF_W = 26  # the label template is 52 px wide; Match.x is its centre
DIGITS_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "templates" / "digits"

# green digit mask (measured digit median H60 S165 V225)
GREEN_LO = (35, 90, 170)
GREEN_HI = (85, 255, 255)

CANVAS_W, CANVAS_H = 14, 18  # every glyph is centred on this canvas before matching
MIN_H, MAX_H = 14, 20  # component height of a digit
MIN_W, MAX_W = 4, 16   # a wider blob is two glyphs merged
MIN_AREA = 30
MAX_GAP = 8  # px between glyphs; a wider gap ends the number
MAX_DIGITS = 6
ACCEPT_SCORE = 0.80
# best-second: real "8" of frame g3 vs "6" is only 0.07 apart (leave-one-out over all 44 real
# glyphs: 44/44 correct, smallest correct margin 0.06), so 0.05 is the largest usable margin
ACCEPT_MARGIN = 0.05


@dataclass(frozen=True)
class DigitSpec:
    """Everything that depends on the font size / source of a digit reader (D27 reuses the
    reader for the boss page's DEF numbers, whose glyphs are ~22 px high instead of 16-17)."""
    canvas_w: int = CANVAS_W
    canvas_h: int = CANVAS_H
    min_h: int = MIN_H
    max_h: int = MAX_H
    min_w: int = MIN_W
    max_w: int = MAX_W
    min_area: int = MIN_AREA
    max_gap: int = MAX_GAP
    max_digits: int = MAX_DIGITS
    accept_score: float = ACCEPT_SCORE
    accept_margin: float = ACCEPT_MARGIN


EXP_SPEC = DigitSpec()

# bands relative to the label match (centre x, y), reference coordinates
EXP_DX = (LABEL_HALF_W + 3, LABEL_HALF_W + 110)
EXP_DY = (-14, 14)
DMG_X = (700, 880)
DMG_DY = (18, 52)


@dataclass(frozen=True)
class ExpReading:
    exp_per_min: int | None  # None = box seen but the number was not read with confidence
    dmg_per_sec: int | None
    label: Match


def load_digit_templates(directory: str | Path = DIGITS_DIR) -> dict[int, np.ndarray]:
    """d0..d9.png -> {digit: 18x14 uint8 array (0/255)}."""
    out: dict[int, np.ndarray] = {}
    for d in range(10):
        p = Path(directory) / f"d{d}.png"
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None or img.shape != (CANVAS_H, CANVAS_W):
            raise ValueError(f"missing or wrong-sized digit template: {p}")
        out[d] = img
    return out


_cache: dict[str, dict[int, np.ndarray]] = {}


def _default_digits() -> dict[int, np.ndarray]:
    key = str(DIGITS_DIR)
    if key not in _cache:
        _cache[key] = load_digit_templates(DIGITS_DIR)
    return _cache[key]


def green_mask(band_bgr: np.ndarray) -> np.ndarray:
    return cv2.inRange(cv2.cvtColor(band_bgr, cv2.COLOR_BGR2HSV), GREEN_LO, GREEN_HI)


def glyph_components(mask: np.ndarray, spec: DigitSpec = EXP_SPEC
                     ) -> list[tuple[int, int, int, int]] | None:
    """Digit-shaped components (x, y, w, h), left to right, up to the first wide gap.

    None if a digit-high component is wider than a glyph (two digits merged)."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    comps = [tuple(int(v) for v in stats[i][:4]) for i in range(1, n)
             if spec.min_h <= stats[i][3] <= spec.max_h and stats[i][4] >= spec.min_area]
    comps.sort()
    kept: list[tuple[int, int, int, int]] = []
    for c in comps:
        if kept and c[0] - (kept[-1][0] + kept[-1][2]) > spec.max_gap:
            break
        kept.append(c)
    if any(c[2] > spec.max_w for c in kept):
        return None
    return [c for c in kept if c[2] >= spec.min_w]


def glyph_canvas(mask: np.ndarray, box: tuple[int, int, int, int],
                 spec: DigitSpec = EXP_SPEC) -> np.ndarray | None:
    """The component's bbox centred (not stretched) on a canvas_h x canvas_w canvas, or None."""
    x, y, w, h = box
    if w > spec.canvas_w or h > spec.canvas_h:
        return None
    canvas = np.zeros((spec.canvas_h, spec.canvas_w), np.uint8)
    oy, ox = (spec.canvas_h - h) // 2, (spec.canvas_w - w) // 2
    canvas[oy:oy + h, ox:ox + w] = mask[y:y + h, x:x + w]
    return canvas


def _soften(img: np.ndarray) -> np.ndarray:
    """Slight blur so a glyph that landed on a different sub-pixel phase still matches."""
    return cv2.GaussianBlur(img.astype(np.float32) / 255.0, (3, 3), 0.8)


def _score(canvas: np.ndarray, template: np.ndarray) -> float:
    """Best normalised correlation over +-1 px shifts of the glyph against the template."""
    padded = cv2.copyMakeBorder(_soften(canvas), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    r = cv2.matchTemplate(padded, _soften(template), cv2.TM_CCOEFF_NORMED)
    v = float(r.max())
    return v if np.isfinite(v) else -1.0


def read_glyph(canvas: np.ndarray, digits: dict[int, np.ndarray],
               spec: DigitSpec = EXP_SPEC) -> int | None:
    scores = sorted(((_score(canvas, t), d) for d, t in digits.items()), reverse=True)
    if not scores:
        return None
    best, digit = scores[0]
    second = scores[1][0] if len(scores) > 1 else -1.0
    if best < spec.accept_score or best - second < spec.accept_margin:
        return None
    return digit


def read_digits(mask_band: np.ndarray, glyphs: dict[int, np.ndarray],
                spec: DigitSpec = EXP_SPEC) -> int | None:
    """Integer shown by the glyphs in a binary mask band (any non-zero = ink), or None if unsure.

    `glyphs` maps digit -> canvas-sized template; a digit without a template can never be read
    (its glyph is rejected or, at worst, matches nothing confidently), so the number is None."""
    mask = (mask_band > 0).astype(np.uint8) * 255
    comps = glyph_components(mask, spec)
    if not comps or len(comps) > spec.max_digits:
        return None
    text = ""
    for box in comps:
        canvas = glyph_canvas(mask, box, spec)
        if canvas is None:
            return None
        d = read_glyph(canvas, glyphs, spec)
        if d is None:
            return None
        text += str(d)
    if len(text) > 1 and text[0] == "0":
        return None
    return int(text)


def read_number(mask_band: np.ndarray, digits: dict[int, np.ndarray] | None = None) -> int | None:
    """Integer shown by the green EXP/damage digits in a binary mask band, or None if unsure."""
    return read_digits(mask_band, _default_digits() if digits is None else digits, EXP_SPEC)


def _band(frame: np.ndarray, x0: int, x1: int, y0: int, y1: int) -> np.ndarray | None:
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < CANVAS_W or y1 - y0 < CANVAS_H:
        return None
    return green_mask(frame[y0:y1, x0:x1])


def bands(frame: np.ndarray, label: Match) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Green masks of the EXP digit band and the damage digit band, placed from the label."""
    exp_band = _band(frame, label.x + EXP_DX[0], label.x + EXP_DX[1],
                     label.y + EXP_DY[0], label.y + EXP_DY[1])
    dmg_band = _band(frame, DMG_X[0], DMG_X[1], label.y + DMG_DY[0], label.y + DMG_DY[1])
    return exp_band, dmg_band


def read_exp_box(frame: np.ndarray, lib, digits: dict[int, np.ndarray] | None = None
                 ) -> ExpReading | None:
    """Reading of the EXP/damage box, or None when its label is not on the screen."""
    frame = normalize_frame(frame)
    label = lib.find(frame, LABEL)
    if label is None:
        return None
    exp_band, dmg_band = bands(frame, label)
    exp = None if exp_band is None else read_number(exp_band, digits)
    dmg = None if dmg_band is None else read_number(dmg_band, digits)
    return ExpReading(exp, dmg, label)


class ExpStabilizer:
    """A value counts only after two consecutive equal readings (a digit can be caught mid-
    animation). Each of EXP and damage is tracked on its own; unsure/unstable = None."""

    def __init__(self) -> None:
        self._exp: int | None = None
        self._dmg: int | None = None

    def reset(self) -> None:
        self._exp = self._dmg = None

    def update(self, reading: ExpReading | None) -> ExpReading | None:
        if reading is None:
            self.reset()
            return None
        exp = reading.exp_per_min if reading.exp_per_min == self._exp else None
        dmg = reading.dmg_per_sec if reading.dmg_per_sec == self._dmg else None
        self._exp, self._dmg = reading.exp_per_min, reading.dmg_per_sec
        return ExpReading(exp, dmg, reading.label)
