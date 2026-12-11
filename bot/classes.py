"""D58: which class-dependent tasks are verified for which class (templates cut from that class).

A task missing here does not depend on the class. For a listed task, a class that is read from
the game and not in its set is skipped (never guessed, D24); an unread class (None) keeps the
old behaviour so a failed read does not stop a working bot.
"""
from __future__ import annotations

VERIFIED_CLASSES: dict[str, frozenset[str]] = {
    "skills": frozenset({"healer", "archer", "sword", "spear", "ninja", "harp", "saber"}),  # templates cut from a healer; archer page checked on real frames (2026-12-11)
    "qi_upgrade": frozenset({"healer"}),  # qi page templates were cut from a healer
}


def task_allowed_for_class(task: str, char_class: str | None) -> bool:
    ok = VERIFIED_CLASSES.get(task)
    return ok is None or char_class is None or char_class in ok
