"""Detector: one frame (+ foreground app) -> Snapshot. Pure apart from the template library."""
from __future__ import annotations

import cv2
import numpy as np

from bot.states.quest_categories import CATEGORIES
from bot.states.types import Snapshot, State
from bot.vision.charclass import read_class
from bot.vision.bars import read_bar
from bot.vision.equip_list import read_view
from bot.vision.def_box import DefStabilizer, read_def_box
from bot.vision.exp_box import ExpReading, ExpStabilizer, read_exp_box
from bot.vision.guide import find_guide_bubble
from bot.vision.guide_text import GuideTextLibrary
from bot.vision.lock_icon import find_lock_icon
from bot.vision.templates import Match
from bot.vision.level import read_level
from bot.vision.quest_rows import tracked_row_y
from bot.vision.quest_sig import quest_signature
from bot.vision.greentag import find_recommended_tags
from bot.vision.reddot import classify_qi_dots, classify_skill_dots, find_red_dots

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
    # opened by the quick-use "ใช้"; drawn over the popup and the mount screen, so it is first
    ("use_more_title", State.USE_MORE),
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
    ("announcement_title_en", State.ANNOUNCEMENT),  # English UI (box phones start in English)
    ("login_icons", State.LOGIN_ENTER),
    # character creation (English UI): the name dialog sits over the customize page, so it is first
    ("char_name_title_en", State.CHAR_NAME),
    ("char_name_title_th", State.CHAR_NAME),
    ("char_customize_header_en", State.CHAR_CUSTOMIZE),
    ("char_customize_header_th", State.CHAR_CUSTOMIZE),
    ("char_create_header_en", State.CHAR_CREATE),
    ("char_create_header_th", State.CHAR_CREATE),
    ("char_select_header", State.CHAR_SELECT),
    ("char_select_header_en", State.CHAR_SELECT),  # English UI
    # map-loading screen: the same gate art as the login background, so it comes after login
    ("loading_gate_art", State.LOADING),
    ("loading_bar_cap", State.LOADING),  # any loading splash (the art rotates)
    ("dungeon_page_title", State.DUNGEON_PAGE),
    # above guide_bubble (the page has its own pink bubble), event_popup_close, menu_back_arrow
    ("boss_page_def_label", State.BOSS_PAGE),
    # the "บอท" page has a close-X that looks like a promo window's: its own title wins
    ("bot_page_title", State.BOT_PAGE),
    # the "ชื่อเสียง" page has the generic back arrow: its own title wins over MENU_SCREEN
    ("bounty_leave_text", State.BOUNTY_DIALOG),  # the leave prompt sits over the board: first
    ("bounty_title", State.BOUNTY_PAGE),
    ("enh_effect_title", State.ENHANCE_EFFECT),  # modal over the enhance page: first
    ("gem_picker_filter", State.GEM_PICKER),  # the list popup sits over the gem page: first
    ("gem_title", State.GEM_PAGE),
    ("enh_title", State.ENHANCE_PAGE),
    ("qi_guide_dialog_text", State.QI_GUIDE_DIALOG),  # modal over the Qi page: first
    ("qi_guide_view_tab", State.QI_GUIDE_VIEW),  # its title "วรยุทธ์" equals our skills page: tab decides
    ("qi_page_title", State.QI_PAGE),
    ("strong_upgrade_row", State.STRONG_POPUP),
    ("reputation_title", State.REPUTATION_PAGE),
    ("arena_title", State.ARENA_PAGE),
    ("arena_exit_button", State.ARENA_RESULT),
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
    ("tap_close_blank_text", State.TAP_TO_CONTINUE),  # "แตะพื้นที่ว่างเพื่อปิด" (rank-up result)
    # pseudo-template: found by shape/colour. Below popups/dialogs, above plain menus so a
    # bubble inside a menu (e.g. "learn skill") is followed instead of the menu being closed.
    # The boss bubble ("ลองท้าทายบอสผู้เล่นได้แล้ว!") sits under the HUD icons and its pink
    # merges with theirs, so the shape finder misses it: its own text template decides.
    ("guide_boss_text", State.GUIDE_HINT),
    # skills page: above the bubble (the page's own bubbles, "เลือกซัพพอร์ต" / "เลือกวิชายุทธ์ที่
    # เรียนรู้ได้", name what the red dots already show; its script follows the dots) and above
    # the generic menu so the page is not closed by Back
    ("skills_page_title", State.SKILLS_PAGE),
    ("char_page_title", State.CHAR_PAGE),  # D58: above the generic menu back arrow it shares
    ("skin_page_title", State.SKIN_PAGE),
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
               "guide_support_text", "guide_equip_text")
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
CHAR_NEXT = ("char_next_button_en", "char_next_button_th")  # "Next Step" of the creation pages (looked up only there)
CHAR_CONFIRM = ("char_name_confirm_en", "char_name_confirm_th")  # "Confirm" of the name dialog (looked up only there)
HUD_TEMPLATE ="hud_caret"
FLAT_STD = 6.0  # grey-level std-dev below this = loading screen (real frames: 0.0)


EXP_STATES = (State.AUTO_MODE, State.IN_DUNGEON, State.FARMING)  # where the EXP box can show


class Detector:
    def __init__(self, library, package: str, guide_finder=find_guide_bubble,
                 exp_reader=read_exp_box, def_reader=read_def_box, dot_finder=find_red_dots,
                 guide_texts=None):
        self._lib = library
        # the guide bubble's text by the shape of its glyphs (assets/guide_texts); empty = off
        self._guide_texts = GuideTextLibrary() if guide_texts is None else guide_texts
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

        key = find_lock_icon(frame)  # the lock screen sits on top of everything and dims the rest
        if key is not None:
            return Snapshot(State.LOCK_SCREEN, app=current_app, matches={"lock_icon": key})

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
                    hit = self._guide_texts.classify(frame, m)  # phone rendering: shape, not template
                    if hit is not None:
                        matches["guide_text:" + hit[0]] = Match(m.x, m.y, hit[1])
                    bi = self._lib.find(frame, "hud_bot_icon")  # level mode works through a tip bubble
                    if bi is not None:
                        matches["hud_bot_icon"] = bi
                if state is State.BOT_PAGE:
                    tags = find_recommended_tags(frame)
                    if tags:
                        matches["green_tag"] = tags[0]
                    for xname in ("promo_close_dialog", "event_popup_close"):
                        xm = self._lib.find(frame, xname)
                        if xm is not None:
                            matches["bot_page_close"] = xm
                            break
                if state is State.BOUNTY_PAGE:
                    for bname in ("bounty_accept_button", "bounty_go_button"):
                        bm = self._lib.find(frame, bname)
                        if bm is not None:
                            matches[bname] = bm
                if state is State.BOUNTY_DIALOG:
                    bm = self._lib.find(frame, "bounty_cancel_button")
                    if bm is not None:
                        matches["bounty_cancel_button"] = bm
                if state is State.QI_GUIDE_DIALOG:
                    cm = self._lib.find(frame, "qi_guide_cancel")
                    if cm is not None:
                        matches["qi_guide_cancel"] = cm
                if state is State.QI_GUIDE_VIEW:
                    bm = self._lib.find(frame, "menu_back_arrow")
                    if bm is not None:
                        matches["menu_back_arrow"] = bm
                if state is State.ENHANCE_EFFECT:
                    cm = self._lib.find(frame, "enh_effect_confirm")
                    if cm is not None:
                        matches["enh_effect_confirm"] = cm
                if state in (State.GEM_PAGE, State.ENHANCE_PAGE):
                    names = (("gem_plus_box", "gem_fuse_button") if state is State.GEM_PAGE
                             else ("enh_button", "enh_maxed"))
                    for gname in names:
                        gm = self._lib.find(frame, gname)
                        if gm is not None:
                            matches[gname] = gm
                    equip = read_view(frame, gems=state is State.GEM_PAGE, levels=state is State.ENHANCE_PAGE)
                    return Snapshot(state, app=current_app, matches=matches, equip=equip)
                if state is State.QI_PAGE:
                    btn = self._lib.find(frame, "qi_upgrade_button")
                    if btn is not None:
                        matches["qi_upgrade_button"] = btn
                    matches.update(classify_qi_dots(self._dot_finder(frame)))
                if state is State.CHAR_PAGE:
                    return Snapshot(state, app=current_app, matches=matches, char_class=read_class(self._lib, frame))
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
                if state in (State.CHAR_CREATE, State.CHAR_CUSTOMIZE, State.CHAR_NAME):
                    for btn_name in (CHAR_CONFIRM if state is State.CHAR_NAME else CHAR_NEXT):
                        btn = self._lib.find(frame, btn_name)
                        if btn is not None:
                            matches[btn_name] = btn
                            break
                if state is State.CHOICE_REQUIRED:
                    for fname in ("faction_fate_button", "faction_confirm_button"):
                        fm = self._lib.find(frame, fname)
                        if fm is not None:
                            matches[fname] = fm
                if state is State.ARENA_PAGE:
                    am = self._lib.find(frame, "arena_challenge_button")
                    if am is not None:
                        matches["arena_challenge_button"] = am
                if state is State.REPUTATION_PAGE:
                    for rname in ("rep_ready_button", "rep_claim_button", "rep_promote_button",
                                  "rep_goto_gem_row", "rep_goto_farm_row", "rep_goto_farm_row2",
                                  "rep_goto_enhance_row", "rep_goto_arena_row", "rep_card_enhance_button", "rep_goto_button"):
                        rm = self._lib.find(frame, rname)
                        if rm is not None:
                            matches[rname] = rm
                if state is State.USE_MORE:
                    cm = self._lib.find(frame, "faction_confirm_button")
                    if cm is not None:
                        matches["faction_confirm_button"] = cm
                if state is State.MOUNT_CHOICE:
                    am = self._lib.find(frame, "mount_animal_rooster")
                    if am is not None:
                        matches["mount_animal_rooster"] = am
                if state is State.POPUP_QUICKUSE:
                    use = self._lib.find(frame, "quickuse_use_button")
                    if use is not None:
                        matches["quickuse_use_button"] = use
                    xm = self._lib.find(frame, "equip_offer_close")  # the popup's own X (same glyph, 25 px left)
                    if xm is not None:
                        matches["quickuse_close_x"] = xm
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
                                boss_def=self._read_def(frame, state),
                                level=read_level(frame) if state is State.GUIDE_HINT else None)

        m = self._lib.find(frame, HUD_TEMPLATE)
        if m is not None:
            matches[HUD_TEMPLATE] = m
            sb = self._lib.find(frame, "strong_button_label")
            if sb is not None:
                for d in self._dot_finder(frame):
                    if sb.x + 5 <= d.x <= sb.x + 45 and sb.y - 90 <= d.y <= sb.y - 35:
                        matches["strong_button_label"] = sb
                        matches["strong_dot"] = d
                        break
            qc = self._lib.find(frame, "quest_done_check")
            if qc is not None:
                matches["quest_done_check"] = qc
            bi = self._lib.find(frame, "hud_bot_icon")  # level mode opens the "บอท" page from it
            if bi is not None:
                matches["hud_bot_icon"] = bi
            for cat in CATEGORIES:
                cm = self._lib.find(frame, cat.template)
                if cm is not None:
                    matches[cat.template] = cm
            return Snapshot(State.FARMING, app=current_app, hp=read_bar(frame, "hp"),
                            mp=read_bar(frame, "mp"), matches=matches,
                            exp=self._read_exp(frame, State.FARMING),
                            level=read_level(frame), quest_row_y=tracked_row_y(frame),
                            quest_sig=quest_signature(frame))
        self._exp_stable.reset()
        self._def_stable.reset()
        if self._is_flat(frame) or self._is_black_caption(frame):
            return Snapshot(State.LOADING, app=current_app)
        return Snapshot(State.UNKNOWN, app=current_app)

    @staticmethod
    def _is_black_caption(frame) -> bool:
        """Story interlude: a black screen with one line of white text (2026-12-04 real frame).
        Over 97% near-black pixels is waited out like a loading screen, never a halt."""
        gray = frame if frame.ndim == 2 else frame.mean(axis=2)
        return float((gray < 25).mean()) >= 0.97

    @staticmethod
    def _is_flat(frame: np.ndarray) -> bool:
        """Near-uniform picture (scene load / fade to a single colour)."""
        # Subsample without averaging: area-resizing would smooth fine texture into "flat".
        sample = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)[::8, ::8]
        return float(sample.std()) < FLAT_STD
