"""D56: the gem-socketing component. Knows nothing about enhancing (that is bot.tasks.enhance).

Tiers: slot 1 of every item first, then slot 2 ... up to `cfg.gem_max_slot`. The list is scrolled:
each tier walks it top to bottom (a swipe that moves nothing = the end), then goes back to the top.
Every tap is derived from the current frame: row geometry from the card borders / the golden frame,
the "+" box and the "ฝัง" button from templates."""
from __future__ import annotations

from bot.config import BotConfig
from bot.states.types import Action, Back, Capture, Snapshot, Swipe, Tap, Wait
from bot.vision.equip_list import same_list

ROW_TAP_X = 450          # inside the item name, clear of the gem circles
ROW_TAP_MIN_Y = 180      # a row cut off by the list top is tapped on its visible part
ROW_LAST_Y = 845         # rows centred below this are cut off at the bottom: their circles are hidden
FIRST_GEM = (845, 360)   # first tile of the gem list popup
SCROLL_DOWN = (390, 760, 390, 300)   # drag up: shows the rows below (moves the list ~294 px)
SCROLL_TOP = (390, 300, 390, 780)    # drag down: back towards the first item
TOP_SWIPES_MAX = 8


class SocketGem:
    def __init__(self, cfg: BotConfig) -> None:
        self._cfg = cfg
        self.leave()

    def leave(self) -> None:
        """Called whenever neither gem screen is showing: a new visit starts from scratch."""
        self._presses = 0
        self._picks = 0
        self._last_key = None
        self._same = 0
        self._blocked = False
        self._unread = 0
        self._tier = 1
        self._need_top = True
        self._top_swipes = 0
        self._expect = None      # "top" | "down": a swipe was sent, judge the next frame
        self._sig = b""

    def _swipe(self, snap: Snapshot, drag, expect: str) -> list[Action]:
        self._expect = expect
        self._sig = snap.equip.sig
        return [Swipe(*drag, label="gem_scroll"), Wait(1.5)]

    def on_page(self, snap: Snapshot) -> list[Action]:
        if not self._cfg.task_on("socket_gem") or snap.equip is None or self._blocked:
            return [Back(), Wait(1.5)]
        if not snap.equip.rows:  # the list is scrolling / not readable: wait a few frames
            self._unread += 1
            if self._unread > 6:
                self._blocked = True
                return [Capture("gem_list_unreadable"), Back(), Wait(1.5)]
            return [Wait(1.0)]
        self._unread = 0
        if self._presses >= self._cfg.gem_visit_max:
            self._blocked = True
            return [Capture("gem_page_stuck"), Back(), Wait(1.5)]
        if self._expect is not None:  # judge the swipe sent last time
            moved = not same_list(self._sig, snap.equip.sig)
            kind, self._expect = self._expect, None
            if kind == "top":
                self._need_top = moved and self._top_swipes < TOP_SWIPES_MAX
            elif not moved:  # the list did not move: this tier reached the bottom
                if self._tier >= self._cfg.gem_max_slot:
                    return [Back(), Wait(1.5)]  # every tier done
                self._tier += 1
                self._need_top = True
                self._top_swipes = 0
        if self._need_top:
            self._top_swipes += 1
            return self._swipe(snap, SCROLL_TOP, "top")
        row = next((r for r in snap.equip.rows
                    if (r.gems or 0) < self._tier and r.cy <= ROW_LAST_Y), None)
        if row is None:
            return self._swipe(snap, SCROLL_DOWN, "down")
        key = (row.cy, self._tier, row.gems, snap.equip.selected)
        self._same = self._same + 1 if key == self._last_key else 0
        self._last_key = key
        if self._same >= self._cfg.gem_pick_max + 4:
            self._blocked = True  # nothing changes (no gems left / a failed socket loop)
            return [Capture("gem_no_progress"), Back(), Wait(1.5)]
        self._presses += 1
        if row.cy != snap.equip.selected:
            return [Tap(ROW_TAP_X, max(row.cy, ROW_TAP_MIN_Y), label="gem_row"), Wait(1.5)]
        plus = snap.matches.get("gem_plus_box")
        if plus is None:
            self._picks = 0  # a gem sits in the box: the last pick worked
        if plus is not None:
            return [Tap(plus.x, plus.y, label="gem_plus"), Wait(1.5)]
        fuse = snap.matches.get("gem_fuse_button")
        if fuse is None:
            return [Wait(1.0)]
        return [Tap(fuse.x, fuse.y, label="gem_fuse"), Wait(2.5)]

    def on_picker(self, snap: Snapshot) -> list[Action]:
        if not self._cfg.task_on("socket_gem"):
            return [Back(), Wait(1.5)]
        if self._picks >= self._cfg.gem_pick_max:
            self._blocked = True  # the list gave nothing: no gem left, stop this visit
            return [Capture("gem_picker_empty"), Back(), Wait(1.5)]
        self._picks += 1
        return [Tap(*FIRST_GEM, label="gem_pick"), Wait(1.5)]
