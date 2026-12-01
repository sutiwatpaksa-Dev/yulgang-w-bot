"""Read HP/MP from the HUD bars by colour (D13): fraction of the bar that is filled.

Calibrated on LDPlayer 9 / 1600x900 (2026-11-30). The filled part is strongly red (HP) or
blue (MP); the empty part is dark. White "173/173" text over the bar is ignored by voting
per column. While the death dialog is open the whole HUD is red-tinted, so HP is
meaningless then (callers must check the dialog first).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bot.vision.frames import normalize_frame

DOMINANCE = 60  # how much the bar colour must exceed the other channels
COLUMN_VOTE = 0.25  # fraction of rows that must be "filled" for a column to count


@dataclass(frozen=True)
class Bar:
    x0: int
    x1: int
    y0: int
    y1: int
    channel: str  # "r" or "b"


BARS: dict[str, Bar] = {
    "hp": Bar(108, 351, 15, 35, "r"),
    "mp": Bar(106, 351, 42, 62, "b"),
}


def read_bar(frame: np.ndarray, name: str) -> float:
    """Fraction (0..1) of the named bar that is filled."""
    bar = BARS[name]
    region = normalize_frame(frame)[bar.y0:bar.y1 + 1, bar.x0:bar.x1 + 1].astype(np.int16)
    blue, green, red = region[..., 0], region[..., 1], region[..., 2]
    if bar.channel == "r":
        dominance = red - np.maximum(green, blue)
    else:
        dominance = blue - np.maximum(green, red)
    filled_rows_per_column = (dominance >= DOMINANCE).mean(axis=0)
    return float((filled_rows_per_column >= COLUMN_VOTE).sum() / region.shape[1])
