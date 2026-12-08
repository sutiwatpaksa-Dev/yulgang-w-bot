"""One-off: build assets/templates/def_digits/d<digit>.png from local real frames (D27).

Usage (from the repo root, with tests/frames present):
    PYTHONPATH=. python tools/make_def_digit_templates.py

TRUTH lists the recommended DEF and our DEF read by eye from each boss-page frame. Each band's
ink glyph count must equal len(str(value)); every glyph is cropped to its bounding box, centred
on the 18x28 canvas and averaged per digit. Only glyph pixels are saved: no account data.

Only the digits that occur in TRUTH get a template (today 87 and 114 -> 1, 4, 7, 8). The reader
returns None for any number containing another digit; add frames here to widen the set.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from bot.vision.def_box import DEF_DIR, DEF_SPEC, cur_mask, rec_mask
from bot.vision.exp_box import glyph_canvas, glyph_components
from bot.vision.frames import normalize_frame

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"

TRUTH = {  # frame -> (recommended DEF, our DEF)
    "boss_page1": (87, 114),
    "boss_page_def32_51": (32, 51),  # fresh2, 2026-12-02: adds the digits 2, 3, 5
    "th_boss_def191_391": (191, 391),  # fresh3, 2026-12-04: adds the digit 9
    "th_boss_def32_50": (32, 50),  # fresh4, 2026-12-08: adds the digit 0
}


def main() -> None:
    samples: dict[int, list[np.ndarray]] = {}
    for name, values in TRUTH.items():
        frame = cv2.imdecode(np.fromfile(str(FRAMES / f"{name}.png"), np.uint8), cv2.IMREAD_COLOR)
        frame = normalize_frame(frame)
        for mask, value in zip((rec_mask(frame), cur_mask(frame)), values):
            comps = glyph_components(mask, DEF_SPEC)
            text = str(value)
            assert comps is not None and len(comps) == len(text), (
                f"{name}: expected {len(text)} glyphs for {value}, got {comps}")
            for box, ch in zip(comps, text):
                canvas = glyph_canvas(mask, box, DEF_SPEC)
                assert canvas is not None, f"{name}: glyph {box} does not fit the canvas"
                samples.setdefault(int(ch), []).append(canvas)
    DEF_DIR.mkdir(parents=True, exist_ok=True)
    for d, imgs in sorted(samples.items()):
        mean = np.mean([i.astype(np.float32) for i in imgs], axis=0)
        out = np.round(mean).astype(np.uint8)  # grey average: keeps the spread between samples
        assert out.shape == (DEF_SPEC.canvas_h, DEF_SPEC.canvas_w)
        cv2.imencode(".png", out)[1].tofile(str(DEF_DIR / f"d{d}.png"))
        print(f"d{d}: {len(imgs)} samples, {int((out > 127).sum())} px")
    print("digits with a template:", sorted(samples))


if __name__ == "__main__":
    main()
