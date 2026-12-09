"""The progress watch: how long has nothing real moved in the game? (docs/progress-watch-design.md)

One pure counter shared by the alert (bot.notify.EventDeriver) and the recovery ladder
(bot.states.policy.Policy), so both see the same thing. Signals: EXP/min > 0, the quest panel's
text changed, a dungeon / boss fight. Cinematics, loading and out-of-game screens pause the
count. Screen NAMES (FARMING, AUTO_MODE ...) are never a signal: a wake <-> lock loop flips them.
"""
from __future__ import annotations

from bot.states.types import Snapshot, State, is_in_game
from bot.vision.quest_sig import changed_cells

SIGNAL_STATES = (State.IN_DUNGEON, State.IN_BOSS_FIGHT)
PAUSE_STATES = (State.CUTSCENE, State.CHAPTER_TITLE, State.LOADING, State.TAP_TO_CONTINUE)


class ProgressWatch:
    def __init__(self, cfg):
        self._cfg = cfg
        self._last: float | None = None
        self._quest_sig: bytes | None = None  # the last quest-panel signature that was readable
        self.idle = 0.0  # in-game seconds without a signal (pauses not counted)
        self.signalled = False  # the last update saw a signal

    def update(self, snap: Snapshot, now: float, paused: bool = False) -> float:
        """Feed one snapshot; returns the idle seconds. `paused`: the caller knows the game is
        not in play (an offline episode)."""
        cfg = self._cfg
        last, self._last = self._last, now
        self.signalled = False
        if cfg.notify_no_signal_s <= 0:
            return self.idle
        dt = 0.0 if last is None else max(0.0, now - last)
        state = snap.state
        value = snap.exp.exp_per_min if snap.exp is not None else None
        quest_moved = False
        if snap.quest_sig is not None:  # an unreadable panel neither signals nor resets
            quest_moved = changed_cells(self._quest_sig, snap.quest_sig) >= cfg.progress_quest_cells
            self._quest_sig = snap.quest_sig
        if state in SIGNAL_STATES or quest_moved or (value is not None and value > 0):
            self.idle, self.signalled = 0.0, True
        elif is_in_game(state) and state not in PAUSE_STATES and not paused:
            self.idle += dt
        return self.idle

    def reset(self) -> None:
        self.idle = 0.0
