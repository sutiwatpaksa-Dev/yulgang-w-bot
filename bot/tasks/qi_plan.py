"""D59 (docs/qi-guide-design.md), phase P1: the "แนะนำจอมเทพ" screens, handled safely.

The bot never opens them yet (P2 will). If the game shows the "เคล็ดลับ" box anyway, press its
own "ยกเลิก"; if another player's plan page is open, leave it with its own back arrow. Both taps
come from templates matched in the current frame; no button = Capture + Halt.
"""
from __future__ import annotations

from bot.states.types import Action, Capture, Halt, Snapshot, Tap, Wait

TRIES = 3  # presses in a row on one screen before giving up


class QiPlan:
    def __init__(self) -> None:
        self.leave()

    def leave(self) -> None:
        self._dialog_taps = 0
        self._view_taps = 0

    def on_dialog(self, snap: Snapshot) -> list[Action]:
        btn = snap.matches.get("qi_guide_cancel")
        if btn is None or self._dialog_taps >= TRIES:
            return [Capture("qi_guide_dialog_stuck"),
                    Halt("the Qi guide box cannot be cancelled: check the screen by hand")]
        self._dialog_taps += 1
        return [Tap(btn.x, btn.y, label="qi_guide_cancel"), Wait(2.0)]

    def on_view(self, snap: Snapshot) -> list[Action]:
        btn = snap.matches.get("menu_back_arrow")
        if btn is None or self._view_taps >= TRIES:
            return [Capture("qi_guide_view_stuck"),
                    Halt("the Qi plan page cannot be left: check the screen by hand")]
        self._view_taps += 1
        return [Tap(btn.x, btn.y, label="qi_guide_view_back"), Wait(2.0)]
