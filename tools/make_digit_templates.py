"""One-off: build assets/templates/digits/d0..d9.png from local real frames (D25).

Usage (from the repo root, with tests/frames present):  PYTHONPATH=. python tools/make_digit_templates.py

TRUTH lists the EXP/min and damage/s read by eye from each frame. Every row's green glyph
count must equal len(str(value)); each glyph is cropped to its bounding box, centred on the
14x18 canvas and averaged per digit. Only glyph pixels are saved: no account data.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from bot.vision.exp_box import (CANVAS_H, CANVAS_W, DIGITS_DIR, LABEL, bands, glyph_canvas,
                                glyph_components)
from bot.vision.templates import TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"

TRUTH = {  # frame -> (EXP per minute, damage per second)
    "auto1": (0, 0),
    "s6": (65, 4),
    "guide_tip1": (119, 86),
    "g3": (183, 11),
    "indungeon1": (274, 108),
    "indungeon2": (5206, 417),
    "indungeon3": (12619, 968),
    "indungeon4": (13238, 986),
}


def main() -> None:
    lib = TemplateLibrary(ROOT / "assets" / "templates")
    samples: dict[int, list[np.ndarray]] = {d: [] for d in range(10)}
    for name, values in TRUTH.items():
        frame = cv2.imdecode(np.fromfile(str(FRAMES / f"{name}.png"), np.uint8), cv2.IMREAD_COLOR)
        label = lib.find(frame, LABEL)
        assert label is not None, f"{name}: label not found"
        for band, value in zip(bands(frame, label), values):
            assert band is not None, f"{name}: band outside the frame"
            comps = glyph_components(band)
            text = str(value)
            assert comps is not None and len(comps) == len(text), (
                f"{name}: expected {len(text)} glyphs for {value}, got {comps}")
            for box, ch in zip(comps, text):
                canvas = glyph_canvas(band, box)
                assert canvas is not None, f"{name}: glyph {box} does not fit the canvas"
                samples[int(ch)].append(canvas)
    missing = [d for d, s in samples.items() if not s]
    assert not missing, f"no samples for digits {missing}"
    DIGITS_DIR.mkdir(parents=True, exist_ok=True)
    for d, imgs in samples.items():
        mean = np.mean([i.astype(np.float32) for i in imgs], axis=0)
        out = np.round(mean).astype(np.uint8)  # grey average: keeps the spread between samples
        assert out.shape == (CANVAS_H, CANVAS_W)
        cv2.imencode(".png", out)[1].tofile(str(DIGITS_DIR / f"d{d}.png"))
        print(f"d{d}: {len(imgs)} samples, {int((out > 127).sum())} px")


if __name__ == "__main__":
    main()
