"""A1: find the highlighted (tracked) row of the quest panel on the left of the HUD.

The tracked row has a bright yellow double border (two lines ~3 px apart, top and bottom) across the
panel width. Other rows have a thin dull border, so only the tracked one gives full-width lines.
Returns the y of its centre, or None when no such pair is found (caller falls back to a fixed point).
"""
from __future__ import annotations

import numpy as np

PANEL_X0, PANEL_X1 = 70, 350
PANEL_Y0, PANEL_Y1 = 170, 520
MIN_LINE = 240        # yellow pixels on a border line (out of 280 columns)
ROW_H_MIN, ROW_H_MAX = 50, 150


def tracked_row_y(frame: np.ndarray) -> int | None:
    if frame is None or frame.ndim != 3 or frame.shape[0] < PANEL_Y1 or frame.shape[1] < PANEL_X1:
        return None
    r = frame[PANEL_Y0:PANEL_Y1, PANEL_X0:PANEL_X1].astype(int)
    m = (r[..., 2] > 200) & (r[..., 1] > 170) & (r[..., 0] < 150) & (r[..., 2] - r[..., 0] > 90)
    line = m.sum(axis=1) >= MIN_LINE
    # a border = a line with another line 2..4 px below it; keep the first line of each pair
    starts = [y for y in range(len(line) - 4)
              if line[y] and not (y > 0 and line[y - 1]) and any(line[y + d] for d in (2, 3, 4))]
    for top, bottom in zip(starts, starts[1:]):
        if ROW_H_MIN <= bottom - top <= ROW_H_MAX:
            # centre between the first line of the top border and the second line of the bottom one
            return PANEL_Y0 + (top + bottom + 3) // 2
    return None
