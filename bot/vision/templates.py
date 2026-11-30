"""Template matching (D13): find known UI pieces (dialogs, buttons) in a frame."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from bot.vision.frames import normalize_frame

DEFAULT_THRESHOLD = 0.85


@dataclass(frozen=True)
class Match:
    x: int  # centre of the match, reference (1600x900) coordinates
    y: int
    score: float


def match_template(frame: np.ndarray, template: np.ndarray,
                   threshold: float = DEFAULT_THRESHOLD) -> Match | None:
    """Best match of `template` in `frame`, or None if below `threshold`."""
    frame = normalize_frame(frame)
    th, tw = template.shape[:2]
    if th > frame.shape[0] or tw > frame.shape[1]:
        return None
    result = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
    _, best, _, loc = cv2.minMaxLoc(result)
    if not np.isfinite(best) or best < threshold:
        return None
    return Match(loc[0] + tw // 2, loc[1] + th // 2, float(best))


class TemplateLibrary:
    """Loads every `<name>.png` in a directory; look templates up by name."""

    def __init__(self, directory: str | Path):
        self._templates: dict[str, np.ndarray] = {}
        for p in sorted(Path(directory).glob("*.png")):
            # np.fromfile + imdecode so non-ASCII Windows paths work
            img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"cannot decode template: {p}")
            self._templates[p.stem] = img

    @property
    def names(self) -> list[str]:
        return sorted(self._templates)

    def find(self, frame: np.ndarray, name: str,
             threshold: float = DEFAULT_THRESHOLD) -> Match | None:
        try:
            template = self._templates[name]
        except KeyError:
            raise KeyError(f"unknown template: {name!r} (have {self.names})") from None
        return match_template(frame, template, threshold)
