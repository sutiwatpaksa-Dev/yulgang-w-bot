#!/usr/bin/env python3
"""Make guide-bubble text references (glyph masks) from captured frames.

    python tools/make_guide_bubble_refs.py more=captures/x.png skills=captures/y.png

Each frame must show the pink bubble with that text. The mask of the bubble's inside is written to
assets/guide_texts/<name>.png (glyphs only: no scene, no account data)."""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.vision.guide import find_guide_bubble  # noqa: E402
from bot.vision.guide_text import DEFAULT_DIR, bubble_mask  # noqa: E402


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
    for arg in argv:
        name, _, path = arg.partition("=")
        if not name or not path or not name.replace("_", "").isalnum():
            print(f"bad argument {arg!r}: expected name=capture.png")
            return 2
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            print(f"cannot read {path}")
            return 1
        bubble = find_guide_bubble(img)
        mask = None if bubble is None else bubble_mask(img, bubble)
        if mask is None:
            print(f"{name}: no guide bubble found in {path}")
            return 1
        out = DEFAULT_DIR / f"{name}.png"
        cv2.imwrite(str(out), (mask > 0).astype(np.uint8) * 255)
        print(f"{name}: wrote {out.relative_to(ROOT)} (glyph pixels {int(mask.sum())})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
