"""Left-hand equipment list shared by the "ตีบวก" and "อัญมณี" pages (D56).

Knows only the list geometry (selected row, row pitch, gem circles, "+N" label). It knows nothing of
either task: each task component reads the rows it needs from the Snapshot's `EquipView`.
Row centres derive from the golden frame of the selected row, so scrolling never breaks the taps."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

ROW_PITCH = 115
ROW_TOP, ROW_BOTTOM = 150, 880   # rows centred outside this band are cut off by the screen edge
LIST_X = (240, 540)
GEM_CIRCLES_X = (360, 407, 453, 500)
GEM_CIRCLE_DY = 23               # circle centres sit this far below the row centre
CARD_LINE = (110, 158, 63)      # BGR of the card border lines (pairs 15 px apart, pitch 115)
GEM_FILLED_MIN = 85              # mean brightness of a filled circle ~120, an empty one ~50
LEVEL_ROI = (404, 8, 436, 40)    # "+N" label of a row (x0, dy0, x1, dy1), relative to the row centre
LEVEL_MIN_SCORE = 0.9
LEVEL_DIGITS = 6                 # templates enh_lv_0 .. enh_lv_5 exist; higher digits stay unknown
TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "assets" / "templates"


@dataclass(frozen=True)
class RowInfo:
    cy: int
    gems: int | None = None    # filled gem circles (gem page only)
    level: int | None = None   # enhance level "+N" (enhance page only); None = not readable


@dataclass(frozen=True)
class EquipView:
    selected: int | None       # centre y of the selected row; None = off screen / not found
    rows: tuple[RowInfo, ...]  # visible rows, top to bottom (empty = the list is not readable now)
    sig: bytes = b""           # coarse picture of the list: equal before/after a swipe = list end


def selected_row_center(frame: np.ndarray) -> int | None:
    """Centre y of the row inside the golden selection frame (its top and bottom border lines)."""
    b, g, r = (frame[:, LIST_X[0]:LIST_X[1], i].astype(np.int16) for i in range(3))
    gold = ((r > 230) & (g > 170) & (b < 90)).mean(axis=1) > 0.6
    ys = np.flatnonzero(gold)
    if ys.size < 2:
        return None
    top = int(ys[0])
    bottom = int(ys[ys >= top + 60][-1]) if (ys >= top + 60).any() else None
    return None if bottom is None else (top + bottom) // 2


def row_centers(selected: int) -> list[int]:
    first = selected - ROW_PITCH * ((selected - ROW_TOP) // ROW_PITCH)
    return [y for y in range(first, ROW_BOTTOM, ROW_PITCH) if ROW_TOP <= y <= ROW_BOTTOM]


def gems_filled(frame: np.ndarray, cy: int) -> int:
    y = cy + GEM_CIRCLE_DY
    count = 0
    for x in GEM_CIRCLES_X:
        patch = frame[max(0, y - 5):y + 6, x - 5:x + 6]
        if patch.size and float(patch.mean()) >= GEM_FILLED_MIN:
            count += 1
    return count


@lru_cache(maxsize=1)
def _level_templates() -> tuple:
    out = []
    for n in range(LEVEL_DIGITS):
        img = cv2.imdecode(np.fromfile(str(TEMPLATE_DIR / f"enh_lv_{n}.png"), np.uint8), cv2.IMREAD_COLOR)
        out.append(img)
    return tuple(out)


def read_level(frame: np.ndarray, cy: int) -> int | None:
    x0, d0, x1, d1 = LEVEL_ROI
    crop = frame[max(0, cy + d0):cy + d1, x0:x1]
    best, best_score = None, LEVEL_MIN_SCORE
    for n, tpl in enumerate(_level_templates()):
        if crop.shape[0] < tpl.shape[0] or crop.shape[1] < tpl.shape[1]:
            continue
        score = float(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED).max())
        if score >= best_score:
            best, best_score = n, score
    return best


def card_phase_center(frame: np.ndarray) -> int | None:
    """A row centre derived from the card border lines (works when the selected row is off screen)."""
    tgt = np.array(CARD_LINE)
    cols = frame[:, 260:520].astype(np.int16)
    frac = (np.abs(cols - tgt).max(axis=2) <= 10).mean(axis=1)
    ys = [y for y in range(ROW_TOP - 20, 900) if frac[y] > 0.6]
    votes: dict[int, int] = {}
    for y in ys:
        if any(abs((y + 15) - z) <= 1 for z in ys):
            ph = (y - 50) % ROW_PITCH
            votes[ph] = votes.get(ph, 0) + 1
    if not votes:
        return None
    return max(votes, key=votes.get)


def list_signature(frame: np.ndarray) -> bytes:
    gray = cv2.cvtColor(frame[ROW_TOP:ROW_BOTTOM, LIST_X[0]:LIST_X[1]], cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (24, 32), interpolation=cv2.INTER_AREA).tobytes()


def same_list(a: bytes, b: bytes) -> bool:
    """True when two list pictures match (the list did not move, i.e. a swipe hit the end)."""
    if not a or not b or len(a) != len(b):
        return False
    diff = np.abs(np.frombuffer(a, np.uint8).astype(np.int16) - np.frombuffer(b, np.uint8).astype(np.int16))
    return float(diff.mean()) < 3.0


def read_view(frame: np.ndarray, *, gems: bool = False, levels: bool = False) -> EquipView:
    sel = selected_row_center(frame)
    if sel is not None:
        centers = row_centers(sel)
    else:
        ph = card_phase_center(frame)
        if ph is None:
            return EquipView(None, (), list_signature(frame))
        centers = [y for y in range(ph, ROW_BOTTOM, ROW_PITCH) if ROW_TOP <= y <= ROW_BOTTOM]
    rows = tuple(RowInfo(cy, gems_filled(frame, cy) if gems else None,
                         read_level(frame, cy) if levels else None) for cy in centers)
    return EquipView(sel, rows, list_signature(frame))
