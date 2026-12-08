"""Which text does the pink guide bubble show? Told apart by the shape of its glyphs.

`bot.vision.guide` finds the bubble (a solid pink pill) by shape and colour. Its text used to be
recognised with per-text templates cut on LDPlayer, which score only 0.2-0.4 on the box phones'
rendering (2026-12-08), so the phones halted on bubbles the bot already knew. Here the inside of
the pill is cut out, resized to a fixed size and reduced to a white-glyph mask; the mask is
correlated with the stored masks in `assets/guide_texts/<name>.png`. The bubble "breathes" (its
text shifts a few pixels between frames), so both masks are blurred and the best of a +-4 px shift
is taken. Measured on real phone frames (2026-12-08): another capture of the same text scores
0.67-0.83, any other text <= 0.47.

References are glyph masks only (no scene, no account data). Make them with
`tools/make_guide_bubble_refs.py name=capture.png ...`."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from bot.vision.frames import normalize_frame
from bot.vision.templates import Match

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "assets" / "guide_texts"
MASK_W, MASK_H = 240, 40
INSET_X, INSET_Y = 16, 10   # cut off the pill's border and the corner sparkles (reference px)
GLYPH_MIN = 215             # the text is white on a pink body (grey ~150)
SHIFT = 4                  # +- px the text may move between two captures of the same bubble
BLUR = 5
MIN_SCORE = 0.6             # best score needed to name a bubble (same text 0.67-0.83)
MIN_MARGIN = 0.15           # ... and its lead over the second best (other texts <= 0.47)
MIN_BUBBLE_W, MIN_BUBBLE_H = 60, 30


def bubble_mask(frame: np.ndarray, bubble: Match) -> np.ndarray | None:
    """White-glyph mask (float32 0/1, MASK_H x MASK_W) of the inside of a guide bubble found at
    `bubble` (reference coordinates); None when the bubble has no usable size."""
    if bubble.w < MIN_BUBBLE_W or bubble.h < MIN_BUBBLE_H:
        return None
    ref = normalize_frame(frame)
    x0 = max(0, bubble.x - bubble.w // 2 + INSET_X)
    y0 = max(0, bubble.y - bubble.h // 2 + INSET_Y)
    crop = ref[y0:y0 + bubble.h - 2 * INSET_Y, x0:x0 + bubble.w - 2 * INSET_X]
    if crop.shape[0] < 8 or crop.shape[1] < 20:
        return None
    small = cv2.resize(crop, (MASK_W, MASK_H), interpolation=cv2.INTER_AREA)
    return (cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) > GLYPH_MIN).astype(np.float32)


def _blur(mask: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(mask, (BLUR, BLUR), 0)


def _score(mask_blur: np.ndarray, ref_blur: np.ndarray) -> float:
    """Best normalised correlation of the two blurred masks over a +-SHIFT px shift."""
    padded = cv2.copyMakeBorder(mask_blur, SHIFT, SHIFT, SHIFT, SHIFT, cv2.BORDER_CONSTANT, value=0)
    if padded.std() == 0 or ref_blur.std() == 0:
        return 0.0
    best = float(cv2.matchTemplate(padded, ref_blur, cv2.TM_CCOEFF_NORMED).max())
    return best if np.isfinite(best) else 0.0


class GuideTextLibrary:
    """Loads every `<name>.png` glyph mask in a directory; `classify` names a bubble."""

    def __init__(self, directory: str | Path = DEFAULT_DIR):
        self._refs: dict[str, np.ndarray] = {}
        d = Path(directory)
        if d.is_dir():
            for p in sorted(d.glob("*.png")):
                img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
                if img is None:
                    raise ValueError(f"cannot decode guide text reference: {p}")
                if img.shape != (MASK_H, MASK_W):
                    img = cv2.resize(img, (MASK_W, MASK_H), interpolation=cv2.INTER_AREA)
                self._refs[p.stem] = _blur((img > 127).astype(np.float32))

    @property
    def names(self) -> list[str]:
        return sorted(self._refs)

    def classify(self, frame: np.ndarray, bubble: Match) -> tuple[str, float] | None:
        """(name, correlation) of the stored text this bubble shows, or None when unsure."""
        if not self._refs:
            return None
        mask = bubble_mask(frame, bubble)
        if mask is None:
            return None
        mask = _blur(mask)
        scores = sorted(((_score(mask, ref), name) for name, ref in self._refs.items()), reverse=True)
        best, name = scores[0]
        second = scores[1][0] if len(scores) > 1 else 0.0
        if best >= MIN_SCORE and best - second >= MIN_MARGIN:
            return name, best
        return None
