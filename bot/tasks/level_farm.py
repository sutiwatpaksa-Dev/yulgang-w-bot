"""Level-farm component (docs/level-farm-design.md, phase P1): the game's "บอท" page.

P1 keeps the old behaviour exactly: press "ไปเดี๋ยวนี้" of the row tagged with the green "แนะนำ",
placed from the tag found in this very frame; the page's bottom "ไป" (team bot) is never pressed;
otherwise close the page with its matched X. The visit counter resets when the page is left
(`leave`); the run total does not.
"""
from __future__ import annotations

from bot.config import BotConfig
from bot.states.types import Action, Back, Capture, Halt, Snapshot, Tap, Wait

# from the green "แนะนำ" tag to the centre of its row's "ไปเดี๋ยวนี้" button (measured, 1600x900)
GO_DX, GO_DY = -83, 42
TRIES_PER_VISIT = 2
TOTAL_MAX = 60   # "ไปเดี๋ยวนี้" presses over the whole run (one or two per level-up)
OPEN_MAX = 2     # HUD-icon presses per confirmed level
OPEN_TOTAL_MAX = 80  # HUD-icon presses over the whole run
PRESS_PER_LEVEL_MAX = 4  # "ไปเดี๋ยวนี้" presses per confirmed level (two visits)
OVER_MAX = 6     # visits over the per-level press cap before a Halt
MAX_JUMP = 3     # a real level-up is +1..+3; anything else is a misread


class LevelTracker:
    """The character level, confirmed: a new value must be read twice in a row (the first value
    three times); an increase of more than MAX_JUMP or any decrease is a misread and is ignored."""

    def __init__(self) -> None:
        self.level: int | None = None
        self._cand: int | None = None
        self._seen = 0

    def update(self, level: int | None) -> int | None:
        if level is None:
            return self.level
        if self.level is not None and not (self.level < level <= self.level + MAX_JUMP):
            self._cand, self._seen = None, 0
            return self.level
        self._seen = self._seen + 1 if level == self._cand else 1
        self._cand = level
        if self._seen >= (3 if self.level is None else 2):
            self.level, self._cand, self._seen = level, None, 0
        return self.level


class LevelFarm:
    def __init__(self, cfg: BotConfig) -> None:
        self._cfg = cfg
        self._total = 0
        self._opens_total = 0
        self._opens_at: dict[int, int] = {}
        self._presses_at: dict[int, int] = {}
        self._over: dict[int, int] = {}
        self._selected_at: int | None = None   # confirmed level the current spot was chosen at
        self._first_open_done = False
        self._chosen_blind = False   # a spot was chosen while the level was still unconfirmed
        self.tracker = LevelTracker()
        self.leave()

    def leave(self) -> None:
        self._taps = 0

    def _stale(self) -> bool:
        lv = self.tracker.level
        if lv is None:
            return not self._first_open_done   # level unreadable: open once, never loop
        return self._selected_at is None or lv > self._selected_at

    def on_farming(self, snap: Snapshot) -> list[Action]:
        """Level mode: (re)open the "บอท" page from the HUD label matched in this frame when the
        chosen spot is stale (never chosen, or the confirmed level rose since). Capped per level
        and per run."""
        self.tracker.update(snap.level)
        if self._chosen_blind and self.tracker.level is not None:
            self._selected_at = self.tracker.level   # that choice counts for the level now known
            self._chosen_blind = False
        icon = snap.matches.get("hud_bot_icon")
        if icon is None or not self._cfg.task_on("bot_page") or not self._stale():
            return []
        lv = self.tracker.level
        key = lv if lv is not None else -1
        if self._opens_at.get(key, 0) >= OPEN_MAX or self._opens_total >= OPEN_TOTAL_MAX:
            return []
        self._opens_at[key] = self._opens_at.get(key, 0) + 1
        self._opens_total += 1
        self._first_open_done = True
        return [Tap(icon.x, icon.y - 25, label="bot_open"), Wait(2.5)]

    def on_page(self, snap: Snapshot) -> list[Action]:
        self.tracker.update(snap.level)
        lv = self.tracker.level
        if lv is not None:
            self._selected_at = lv   # this visit decides for this level (press or not)
        elif self._selected_at is None:
            self._chosen_blind = True
        close = snap.matches.get("bot_page_close")
        close_action = ([Tap(close.x, close.y, label="bot_page_close"), Wait(1.5)] if close
                        else [Back(), Wait(1.5)])
        if not self._cfg.task_on("bot_page"):
            return close_action
        tag = snap.matches.get("green_tag")
        key = lv if lv is not None else -1
        if tag is None or self._taps >= TRIES_PER_VISIT:
            return close_action
        if self._presses_at.get(key, 0) >= PRESS_PER_LEVEL_MAX:
            # the page keeps coming back at a level it was already pressed for: close it, and
            # after OVER_MAX such visits stop and keep a picture (never loop)
            self._over[key] = self._over.get(key, 0) + 1
            if self._over[key] >= OVER_MAX:
                return [Capture("bot_page_stuck"),
                        Halt("the bot page keeps coming back without progress: check by hand")]
            return close_action
        if self._total >= TOTAL_MAX:
            return [Capture("bot_page_stuck"),
                    Halt("the bot page keeps coming back without progress: check by hand")]
        self._taps += 1
        self._total += 1
        self._presses_at[key] = self._presses_at.get(key, 0) + 1
        return [Tap(tag.x + GO_DX, tag.y + GO_DY, label="bot_go_now"), Wait(3.0)]
