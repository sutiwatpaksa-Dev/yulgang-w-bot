"""D56: the equipment-enhancing component. Knows nothing about gems (that is bot.tasks.socket_gem).

Tiers: the target level is the next multiple of `cfg.enhance_step` above the lowest readable item
level, so every item reaches +5 before any goes to +10. A pass starts at the top of the list and
walks down (the list is scrolled with swipes; a swipe that moves nothing = the end): press "ตีบวก"
until the target / the game's "เลเวลตันแล้ว" label / the press cap, then the row below. Level digits
the bot cannot read yet are never acted on."""
from __future__ import annotations

from bot.config import BotConfig
from bot.states.types import Action, Back, Capture, Snapshot, Swipe, Tap, Wait
from bot.vision.equip_list import ROW_PITCH, same_list

ROW_TAP_X = 450
ROW_TAP_MIN_Y = 180
ROW_LAST_Y = 845
SCROLL_DOWN = (390, 760, 390, 300)   # moves the list ~294 px: the selected row (low on screen) stays visible
SCROLL_TOP = (390, 300, 390, 780)
TOP_SWIPES_MAX = 8


class Enhance:
    def __init__(self, cfg: BotConfig) -> None:
        self._cfg = cfg
        self.leave()

    def leave(self) -> None:
        self._need_top = True
        self._top_swipes = 0
        self._started = False
        self._row_presses = 0
        self._row_key = None
        self._presses = 0
        self._blocked = False
        self._idle = 0
        self._unread = 0
        self._expect = None
        self._sig = b""

    def _target_level(self, rows) -> int | None:
        known = [r.level for r in rows if r.level is not None]
        if not known:
            return None
        step = self._cfg.enhance_step
        return step * (min(known) // step + 1)

    def _swipe(self, snap: Snapshot, drag, expect: str) -> list[Action]:
        self._expect = expect
        self._sig = snap.equip.sig
        return [Swipe(*drag, label="enh_scroll"), Wait(1.5)]

    def on_page(self, snap: Snapshot) -> list[Action]:
        view = snap.equip
        if not self._cfg.task_on("enhance") or view is None or self._blocked:
            return [Back(), Wait(1.5)]
        if not view.rows:  # the list is scrolling / not readable: wait a few frames
            self._unread += 1
            if self._unread > 6:
                self._blocked = True
                return [Capture("enhance_list_unreadable"), Back(), Wait(1.5)]
            return [Wait(1.0)]
        self._unread = 0
        if self._presses >= self._cfg.enhance_visit_max:
            self._blocked = True
            return [Capture("enhance_page_stuck"), Back(), Wait(1.5)]
        if self._expect is not None:
            moved = not same_list(self._sig, view.sig)
            kind, self._expect = self._expect, None
            if kind == "top":
                self._need_top = moved and self._top_swipes < TOP_SWIPES_MAX
            elif not moved:
                return [Back(), Wait(1.5)]  # the list ended: the pass is over
        if self._need_top:
            self._top_swipes += 1
            return self._swipe(snap, SCROLL_TOP, "top")
        target = self._target_level(view.rows)
        if target is None:
            return [Back(), Wait(1.5)]
        if not self._started or view.selected is None:  # begin (or resume) at the top visible row
            self._started = True
            top = view.rows[0]
            if top.cy != view.selected:
                self._row_key = None
                return [Tap(ROW_TAP_X, max(top.cy, ROW_TAP_MIN_Y), label="enh_row"), Wait(1.5)]
        if self._row_key != view.selected:
            self._row_key = view.selected
            self._row_presses = 0
        sel = next((r for r in view.rows if r.cy == view.selected), None)
        maxed = "enh_maxed" in snap.matches
        done = (maxed or sel is None or sel.level is None or sel.level >= target
                or self._row_presses >= self._cfg.enhance_press_max)
        if done:
            below = view.selected + ROW_PITCH
            if below > ROW_LAST_Y:
                return self._swipe(snap, SCROLL_DOWN, "down")  # more rows below: scroll, or the end
            if not any(abs(r.cy - below) <= ROW_PITCH // 2 for r in view.rows):
                return [Back(), Wait(1.5)]  # a short list: no row below (never tap empty space)
            self._row_key = None
            return [Tap(ROW_TAP_X, below, label="enh_row"), Wait(1.5)]
        btn = snap.matches.get("enh_button")
        if btn is None:
            self._idle += 1
            if self._idle > 3:
                self._blocked = True
                return [Capture("enhance_no_button"), Back(), Wait(1.5)]
            return [Wait(1.0)]
        self._idle = 0
        self._row_presses += 1
        self._presses += 1
        return [Tap(btn.x, btn.y, label="enh_press"), Wait(2.0)]
