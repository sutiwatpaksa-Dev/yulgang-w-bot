"""A coarse signature of the quest panel's text: did the quest text change? (progress watch P2)

White text pixels of the panel (left of the HUD, the same area bot.vision.quest_rows searches)
are counted per 10x10-pixel cell. The yellow border of the tracked row is not white, so its
blinking is ignored. Two signatures differ by the number of cells whose white share moved by
more than a quarter. The panel's text changes when the quest advances (a count like 3/10 goes up,
the next quest replaces it), so a long run with no change and no EXP is a stuck bot.
"""
from __future__ import annotations

import numpy as np

from bot.vision.frames import normalize_frame

PANEL = (70, 170, 350, 520)  # x0, y0, x1, y1 (reference 1600x900), as quest_rows
CELL = 10
WHITE_MIN = 200  # every channel above this = text
CELL_STEP = 64  # a cell counts as changed when its white share (0..255) moved by more than this


def quest_signature(frame: np.ndarray) -> bytes | None:
    """One byte per cell: the white share of the cell (0..255). None when the frame is unusable."""
    if frame is None or frame.ndim != 3 or frame.shape[0] < 200 or frame.shape[1] < 300:
        return None
    x0, y0, x1, y1 = PANEL
    roi = normalize_frame(frame)[y0:y1, x0:x1]
    white = (roi.min(axis=2) > WHITE_MIN).astype(np.float32)
    h, w = white.shape[0] // CELL * CELL, white.shape[1] // CELL * CELL
    cells = white[:h, :w].reshape(h // CELL, CELL, w // CELL, CELL).mean(axis=(1, 3))
    return (cells * 255).astype(np.uint8).tobytes()


def changed_cells(a: bytes | None, b: bytes | None) -> int:
    """How many cells differ between two signatures (0 when either is missing or sizes differ)."""
    if a is None or b is None or len(a) != len(b):
        return 0
    d = np.abs(np.frombuffer(a, np.uint8).astype(np.int16) - np.frombuffer(b, np.uint8).astype(np.int16))
    return int((d > CELL_STEP).sum())
