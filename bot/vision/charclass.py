"""D58: read the character's class from the "คลาส" row of the "ตัวละคร" page (read-only, no taps).

One template per class (assets/templates/class_<name>.png). Classes without a template yet
(harp, archer) are never returned: an unreadable row gives None ("unknown"), never a guess.
"""
from __future__ import annotations

CLASSES = ("sword", "ninja", "spear", "harp", "saber", "healer", "archer")


def read_class(lib, frame):
    """-> class name or None. The best template over the threshold wins."""
    best, best_score = None, 0.0
    for c in CLASSES:
        name = f"class_{c}"
        if name not in lib.names:
            continue
        m = lib.find(frame, name)
        if m is not None and m.score > best_score:
            best, best_score = c, m.score
    return best
