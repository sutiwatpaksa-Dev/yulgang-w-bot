"""Detector: one frame (+ foreground app) -> Snapshot. Pure apart from the template library."""
from __future__ import annotations

import cv2
import numpy as np

from bot.states.types import Snapshot, State
from bot.vision.bars import read_bar
from bot.vision.def_box import DefStabilizer, read_def_box
from bot.vision.exp_box import ExpReading, ExpStabilizer, read_exp_box
from bot.vision.guide import find_guide_bubble
from bot.vision.greentag import find_recommended_tags
from bot.vision.reddot import classify_skill_dots, find_red_dots

# Checked in this order; the first template found decides the state. Dialogs that are drawn on
# top of other screens come first (the death dialog over everything, the announcement over the
# login screen, popups over the HUD).
PRIORITY: list[tuple[str, State]] = [
    # D30: the "หลุดจากการเชื่อมต่อ" dialog is modal over everything (HUD, the quick-use popup,
    # promo/revive/load dialogs): it is answered before any other cue can decide the state.
    ("disconnect_title", State.DISCONNECTED),
    ("revive_title", State.DEAD),
    # A permanent choice outranks every dismissable screen so nothing ever taps through it.
    ("faction_choice", State.CHOICE_REQUIRED),
    # Opened by Back on the main screen; sits over everything, so it must be answered first.
    ("quit_confirm_text", State.QUIT_CONFIRM),
    # Load-error dialog over the gate art (0% bar): without this it would read as LOADING.
    ("load_fail_text", State.LOAD_FAILED),
    # The game's "better equipment" popup (D26) opens over the boss result, the character
    # screen, ...: above every other cue so the bot answers it first (equip / close it).
    ("equip_offer_button", State.EQUIP_OFFER),
    # D28: full-screen cards. Below the dialogs above, above the cutscene/menu/guide cues.
    ("chapter_title_label", State.CHAPTER_TITLE),
    ("chapter_title_word", State.CHAPTER_TITLE),  # D36: the card drawn over the live field
    ("skin_reward_title", State.SKIN_REWARD),
    ("mount_choice_button", State.MOUNT_CHOICE),
    ("jigsaw_instruction", State.JIGSAW),
    # EXP dungeon (D24). Inside it the "ออก" exit button lies in cutscene_skip's ROI, so these
    # must outrank CUTSCENE/menu/popup cues: a CUTSCENE read there would tap Exit.
    ("dungeon_result_title", State.DUNGEON_RESULT),  # dialog over the dungeon scene wins
    ("dungeon_timer_label", State.IN_DUNGEON),
    # Personal boss (D27): same reasoning. The in-fight "ออก" button (~1480,45) lies inside
    # cutscene_skip's ROI, so a CUTSCENE read there would tap it and abandon the fight.
    # boss_result_title and dungeon_result_title differ by their text only.
    ("boss_result_title", State.BOSS_RESULT),
    ("boss_fight_title", State.IN_BOSS_FIGHT),
    # D32: the offline-reward window ("บอท" > "รับ"). Below dungeon_result_title: the pet-reward
    # dialog stacks over this window, so the dialog is answered first. Above the promo X cues,
    # auto mode, the event popup and the quick-use popup that are drawn over it.
    ("offline_reward_label", State.OFFLINE_REWARD),
    # D29: shop/event windows with their own close-X. The big (white) X and the cloud-bot X are
    # unique art, so they sit here, above the HUD/menu cues; the round-gold "dialog" X is the
    # generic close button of every dialog (announcement, quick-use, quit, quest detail ...), so
    # it is the LAST entry below. Money cues (US$ / "ซื้อ") never decide a state.
    ("promo_close_big", State.PROMO_WINDOW),
    ("promo_close_cloud", State.PROMO_WINDOW),
    # The game's "continuous mode" dims everything (popups included) and is the screen a long
    # farm is expected to sit on, so it outranks popups and the HUD.
    ("auto_mode_title", State.AUTO_MODE),
    ("announcement_title", State.ANNOUNCEMENT),
    ("login_icons", State.LOGIN_ENTER),
    ("char_select_header", State.CHAR_SELECT),
    # map-loading screen: the same gate art as the login background, so it comes after login
    ("loading_gate_art", State.LOADING),
    ("dungeon_page_title", State.DUNGEON_PAGE),
    # above guide_bubble (the page has its own pink bubble), event_popup_close, menu_back_arrow
    ("boss_page_def_label", State.BOSS_PAGE),
    # the "บอท" page has a close-X that looks like a promo window's: its own title wins
    ("bot_page_title", State.BOT_PAGE),
    ("quest_follow_button", State.QUEST_DETAIL),
    ("boss_challenge_row", State.BOSS_PROMPT),
    # the same row, faded in under the "ยินดีด้วยได้รับอุปกรณ์ใหม่" banner (text peaks ~190, not 200+)
    ("boss_challenge_row_dim", State.BOSS_PROMPT),
    ("event_popup_close", State.EVENT_POPUP),
    ("quick_use_title", State.POPUP_QUICKUSE),
    ("map_globe", State.MAP_OPEN),
    ("cutscene_skip", State.CUTSCENE),
    ("cutscene_skip_b", State.CUTSCENE),  # D36: same button on a gold backdrop (white-text mask)
    ("tap_to_continue_text", State.TAP_TO_CONTINUE),
    # pseudo-template: found by shape/colour. Below popups/dialogs, above plain menus so a
    # bubble inside a menu (e.g. "learn skill") is followed instead of the menu being closed.
    # The boss bubble ("ลองท้าทายบอสผู้เล่นได้แล้ว!") sits under the HUD icons and its pink
    # merges with theirs, so the shape finder misses it: its own text template decides.
    ("guide_boss_text", State.GUIDE_HINT),
    # skills page: above the bubble (the page's own bubbles, "เลือกซัพพอร์ต" / "เลือกวิชายุทธ์ที่
    # เรียนรู้ได้", name what the red dots already show; its script follows the dots) and above
    # the generic menu so the page is not closed by Back
    ("skills_page_title", State.SKILLS_PAGE),
    ("guide_bubble", State.GUIDE_HINT),
    # Full-screen menus share this back arrow with the character-select screen (listed above,
    # so it wins there). Sits low so dialogs/popups on top of a menu are handled first.
    ("menu_back_arrow", State.MENU_SCREEN),
    # Last: only a window that no known screen claims (a known dialog with this X keeps its own
    # state); still above the plain-HUD fallback, so a promo window over the HUD is caught.
    ("promo_close_dialog", State.PROMO_WINDOW),
]
GUIDE = "guide_bubble"
# Bubble texts the bot knows how to act on (see Policy.GUIDE_TARGETS). The pink bubble only
# *names* the button to press; it is not tappable and its text changes per tutorial step.
GUIDE_TEXTS = ("guide_skills_text", "guide_boss_text", "guide_more_text",
               "guide_support_text")
EVENT_GO = "event_go_button"  # the popup's first-row "ไป" button (looked up only in EVENT_POPUP)
EQUIP_CLOSE = "equip_offer_close"  # the offer's X (identical to the quick-use X: only looked up in EQUIP_OFFER)
SKIN_BUTTON = "skin_reward_button"  # "ยืนยัน" of the skin reward (looked up only in SKIN_REWARD)
# D29: the X buttons of a promo window in tap-preference order, and the money cues that only
# make the policy keep a picture (both looked up only in PROMO_WINDOW).
PROMO_X = ("promo_close_dialog", "promo_close_big", "promo_close_cloud")
PROMO_MONEY = ("promo_price_usd", "promo_buy_button")
# D30: the dialog's "ยืนยัน" glyphs (the only thing the bot taps there) and the maintenance strip
# "(-406)"; looked up only once the title decided DISCONNECTED, so a quick-use popup's buttons
# can never decide a state.
DISCONNECT_EXTRAS = ("disconnect_confirm", "disconnect_maint_406")
# D32: buttons the bot may tap, in tap-preference order, looked up only in their own state:
# the reward dialog's own "ยืนยัน" / "ปิด" (DUNGEON_RESULT) and, in OFFLINE_REWARD, the window's
# "รับ" and its round-gold close-X. The paid "ไปเปิดใช้ >>" link has deliberately NO template.
REWARD_BUTTONS = ("reward_btn_confirm", "reward_btn_close")
OFFLINE_EXTRAS = ("offline_claim_button", "promo_close_dialog")
HUD_TEMPLATE ="hud_caret"
FLAT_STD = 6.0  # grey-level std-dev below this = loading screen (real frames: 0.0)


EXP_STATES = (State.AUTO_MODE, State.IN_DUNGEON, State.FARMING)  # where the EXP box can show


class Detector:
    def __init__(self, library, package: str, guide_finder=find_guide_bubble,
                 exp_reader=read_exp_box, def_reader=read_def_box, dot_finder=find_red_dots):
        self._lib = library
        self._dot_finder = dot_finder
        self._package = package
        self._guide_finder = guide_finder
        self._exp_reader = exp_reader
        self._exp_stable = ExpStabilizer()
        self._def_reader = def_reader
        self._def_stable = DefStabilizer()

    def _read_exp(self, frame: np.ndarray, state: State) -> ExpReading | None:
        if state not in EXP_STATES:
            self._exp_stable.reset()
            return None
        return self._exp_stable.update(self._exp_reader(frame, self._lib))

    def _read_def(self, frame: np.ndarray, state: State):
        if state is not State.BOSS_PAGE:
            self._def_stable.reset()
            return None
        return self._def_stable.update(self._def_reader(frame))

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
                if state is State.BOT_PAGE:
                    tags = find_recommended_tags(frame)
                    if tags:
                        matches["green_tag"] = tags[0]
                    for xname in ("promo_close_dialog", "event_popup_close"):
                        xm = self._lib.find(frame, xname)
                        if xm is not None:
                            matches["bot_page_close"] = xm
                            break
                if state is State.SKILLS_PAGE:
                    matches.update(classify_skill_dots(self._dot_finder(frame)))
                    train = self._lib.find(frame, "skill_train_button")
                    if train is not None:
                        matches["skill_train_button"] = train
                if state is State.EQUIP_OFFER:
                    close = self._lib.find(frame, EQUIP_CLOSE)
                    if close is not None:
                        matches[EQUIP_CLOSE] = close
                if state is State.SKIN_REWARD:
                    btn = self._lib.find(frame, SKIN_BUTTON)
                    if btn is not None:
                        matches[SKIN_BUTTON] = btn
                if state is State.EVENT_POPUP:
                    go = self._lib.find(frame, EVENT_GO)
                    if go is not None:
                        matches[EVENT_GO] = go
                if state is State.DISCONNECTED:
                    for extra in DISCONNECT_EXTRAS:
                        em = self._lib.find(frame, extra)
                        if em is not None:
                            matches[extra] = em
                if state in (State.DUNGEON_RESULT, State.OFFLINE_REWARD):
                    extras = (REWARD_BUTTONS if state is State.DUNGEON_RESULT
                              else OFFLINE_EXTRAS)
                    for extra in extras:
                        em = self._lib.find(frame, extra)
                        if em is not None:
                            matches[extra] = em
                if state is State.PROMO_WINDOW:
                    for extra in (*PROMO_X, *PROMO_MONEY):
                        if extra not in matches:
                            em = self._lib.find(frame, extra)
                            if em is not None:
                                matches[extra] = em
                # No HP/MP here: a dialog covers the HUD (and the HUD is red-tinted when dead).
                return Snapshot(state, app=current_app, matches=matches,
                                exp=self._read_exp(frame, state),
                                boss_def=self._read_def(frame, state))

        m = self._lib.find(frame, HUD_TEMPLATE)
        if m is not None:
            matches[HUD_TEMPLATE] = m
            return Snapshot(State.FARMING, app=current_app, hp=read_bar(frame, "hp"),
                            mp=read_bar(frame, "mp"), matches=matches,
                            exp=self._read_exp(frame, State.FARMING))
        self._exp_stable.reset()
        self._def_stable.reset()
        if self._is_flat(frame):
            return Snapshot(State.LOADING, app=current_app)
        return Snapshot(State.UNKNOWN, app=current_app)

    @staticmethod
    def _is_flat(frame: np.ndarray) -> bool:
        """Near-uniform picture (scene load / fade to a single colour)."""
        # Subsample without averaging: area-resizing would smooth fine texture into "flat".
        sample = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)[::8, ::8]
        return float(sample.std()) < FLAT_STD
