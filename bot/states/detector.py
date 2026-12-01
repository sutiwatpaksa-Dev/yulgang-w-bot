"""Detector: one frame (+ foreground app) -> Snapshot. Pure apart from the template library."""
from __future__ import annotations

import cv2
import numpy as np

from bot.states.types import Snapshot, State
from bot.vision.bars import read_bar
from bot.vision.exp_box import ExpReading, ExpStabilizer, read_exp_box
from bot.vision.guide import find_guide_bubble

# Checked in this order; the first template found decides the state. Dialogs that are drawn on
# top of other screens come first (the death dialog over everything, the announcement over the
# login screen, popups over the HUD).
PRIORITY: list[tuple[str, State]] = [
    ("revive_title", State.DEAD),
    # A permanent choice outranks every dismissable screen so nothing ever taps through it.
    ("faction_choice", State.CHOICE_REQUIRED),
    # Opened by Back on the main screen; sits over everything, so it must be answered first.
    ("quit_confirm_text", State.QUIT_CONFIRM),
    # Load-error dialog over the gate art (0% bar): without this it would read as LOADING.
    ("load_fail_text", State.LOAD_FAILED),
    ("mount_choice_button", State.MOUNT_CHOICE),
    ("jigsaw_instruction", State.JIGSAW),
    # EXP dungeon (D24). Inside it the "ออก" exit button lies in cutscene_skip's ROI, so these
    # must outrank CUTSCENE/menu/popup cues: a CUTSCENE read there would tap Exit.
    ("dungeon_result_title", State.DUNGEON_RESULT),  # dialog over the dungeon scene wins
    ("dungeon_timer_label", State.IN_DUNGEON),
    # The game's "continuous mode" dims everything (popups included) and is the screen a long
    # farm is expected to sit on, so it outranks popups and the HUD.
    ("auto_mode_title", State.AUTO_MODE),
    ("announcement_title", State.ANNOUNCEMENT),
    ("login_icons", State.LOGIN_ENTER),
    ("char_select_header", State.CHAR_SELECT),
    # map-loading screen: the same gate art as the login background, so it comes after login
    ("loading_gate_art", State.LOADING),
    ("dungeon_page_title", State.DUNGEON_PAGE),
    ("quest_follow_button", State.QUEST_DETAIL),
    ("boss_challenge_row", State.BOSS_PROMPT),
    ("event_popup_close", State.EVENT_POPUP),
    ("quick_use_title", State.POPUP_QUICKUSE),
    ("map_globe", State.MAP_OPEN),
    ("cutscene_skip", State.CUTSCENE),
    ("tap_to_continue_text", State.TAP_TO_CONTINUE),
    # pseudo-template: found by shape/colour. Below popups/dialogs, above plain menus so a
    # bubble inside a menu (e.g. "learn skill") is followed instead of the menu being closed.
    ("guide_bubble", State.GUIDE_HINT),
    # Full-screen menus share this back arrow with the character-select screen (listed above,
    # so it wins there). Sits low so dialogs/popups on top of a menu are handled first.
    ("menu_back_arrow", State.MENU_SCREEN),
]
GUIDE = "guide_bubble"
# Bubble texts the bot knows how to act on (see Policy.GUIDE_TARGETS). The pink bubble only
# *names* the button to press; it is not tappable and its text changes per tutorial step.
GUIDE_TEXTS = ("guide_skills_text",)
EVENT_GO = "event_go_button"  # the popup's first-row "ไป" button (looked up only in EVENT_POPUP)
HUD_TEMPLATE ="hud_caret"
FLAT_STD = 6.0  # grey-level std-dev below this = loading screen (real frames: 0.0)


EXP_STATES = (State.AUTO_MODE, State.IN_DUNGEON, State.FARMING)  # where the EXP box can show


class Detector:
    def __init__(self, library, package: str, guide_finder=find_guide_bubble,
                 exp_reader=read_exp_box):
        self._lib = library
        self._package = package
        self._guide_finder = guide_finder
        self._exp_reader = exp_reader
        self._exp_stable = ExpStabilizer()

    def _read_exp(self, frame: np.ndarray, state: State) -> ExpReading | None:
        if state not in EXP_STATES:
            self._exp_stable.reset()
            return None
        return self._exp_stable.update(self._exp_reader(frame, self._lib))

    def detect(self, frame: np.ndarray, current_app: str | None) -> Snapshot:
        # A different app in front (launcher, system dialog) means the game is not running.
        # `None` is a momentarily unknown focus: trust the screen instead of restarting.
        if current_app is not None and current_app != self._package:
            return Snapshot(State.NOT_RUNNING, app=current_app)

        matches = {}
        for name, state in PRIORITY:
            m = self._guide_finder(frame) if name == GUIDE else self._lib.find(frame, name)
            if m is not None:
                matches[name] = m
                if state is State.GUIDE_HINT:
                    for text in GUIDE_TEXTS:
                        tm = self._lib.find(frame, text)
                        if tm is not None:
                            matches[text] = tm
                if state is State.EVENT_POPUP:
                    go = self._lib.find(frame, EVENT_GO)
                    if go is not None:
                        matches[EVENT_GO] = go
                # No HP/MP here: a dialog covers the HUD (and the HUD is red-tinted when dead).
                return Snapshot(state, app=current_app, matches=matches,
                                exp=self._read_exp(frame, state))

        m = self._lib.find(frame, HUD_TEMPLATE)
        if m is not None:
            matches[HUD_TEMPLATE] = m
            return Snapshot(State.FARMING, app=current_app, hp=read_bar(frame, "hp"),
                            mp=read_bar(frame, "mp"), matches=matches,
                            exp=self._read_exp(frame, State.FARMING))
        self._exp_stable.reset()
        if self._is_flat(frame):
            return Snapshot(State.LOADING, app=current_app)
        return Snapshot(State.UNKNOWN, app=current_app)

    @staticmethod
    def _is_flat(frame: np.ndarray) -> bool:
        """Near-uniform picture (scene load / fade to a single colour)."""
        # Subsample without averaging: area-resizing would smooth fine texture into "flat".
        sample = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)[::8, ::8]
        return float(sample.std()) < FLAT_STD
