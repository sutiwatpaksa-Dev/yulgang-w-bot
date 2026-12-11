"""Policy: Snapshot -> list of Actions. No I/O, time comes from an injected clock (testable).

Handlers do one small thing and return; the brain re-reads the screen next poll (design §3).
"""
from __future__ import annotations

from typing import Callable

from bot.config import BotConfig
from bot.classes import task_allowed_for_class
from bot.states.detector import PROMO_MONEY, PROMO_X, REWARD_BUTTONS
from bot.states.quest_categories import CATEGORIES
from bot.tasks.enhance import Enhance
from bot.tasks.level_farm import LevelFarm
from bot.tasks.qi_plan import QiPlan
from bot.tasks.socket_gem import SocketGem
from bot.progress import ProgressWatch
from bot.states.types import (Action, Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Swipe,
                              Tap, Wait, is_in_game)

GAME_LAUNCH_WAIT_S = 30.0  # cold start (logo, announcement) takes a while
# bubble text template -> the ui_points button the bubble tells us to press
LOCK_DRAG_MAX = 3  # lock-screen drags in a row without a healthy screen in between -> halt
LOCK_DRAG_UP = 190  # px the key is dragged up (tested on 4 box phones; 90 px is too short)
UNLOCK_EXIT_S = 20.0  # a continuous-mode page this soon after a drag is left by the exit tap
AUTO_WAKE_MAX = 8  # consecutive wake taps that do not leave continuous mode -> halt
LOCK_KEY_WAIT_S = 1.3  # the lock key shows ~1.0 s after the wake tap and stays ~2.9 s: drag its spot inside that window
_PROGRESS_SCREENS = (State.FARMING, State.AUTO_MODE, State.IN_DUNGEON, State.IN_BOSS_FIGHT)  # C4
_GAME_DOWN_SCREENS = (State.DISCONNECTED, State.LOAD_FAILED, State.NOT_RUNNING, State.LOGIN_ENTER)  # own restart / give-up logic: not counted
GUIDE_TARGETS = {"guide_skills_text": "skills_button", "guide_boss_text": "boss_icon",
                 "guide_more_text": "more_button", "guide_support_text": "support_tab",
                 "guide_equip_text": "gear_icon"}
# D61: bubble text recognised by the shape of its glyphs (bot.vision.guide_text; the template route
# above scores 0.2-0.4 on the box phones): class -> the button it names
GUIDE_CLASS_TARGETS = {"more": "more_button", "skills": "skills_button",
                       "learnnew": "more_button",  # "รีบไปเรียนรู้วิชายุทธ์ใหม่สิ!" (Lv.3-4): names the same menu
                       "equip": "gear_icon", "equipopen": "gear_icon"}
# Recognised bubbles that only inform ("tap the main quest", a warp tip, "EXP dungeon is open"):
# nothing to press for them and they may stay on screen for minutes, so they never halt the bot.
GUIDE_TIPS = ("mainquest", "tipwarp", "selectplayer", "expdungeon")
UNKNOWN_CAPTURE_COOLDOWN_S = 60.0  # at most one "unknown screen" picture per minute
# D32: reward dialog / offline window. A reward or claim button right of this x is never tapped
# (the quick-use popup's "ใช้" and the paid "ไปเปิดใช้ >>" link live there).
REWARD_MAX_X = 950
OFFLINE_RESULT_WAIT_S = 30.0  # a reward dialog this soon after the claim tap = the claim's result
OFFLINE_GUARD_WINDOW_S = 120.0  # offline_max_taps counts taps within this window

EVENT_ROW_PITCH = 150  # level-up activity popup: distance between two rows ("ไป" buttons)
EVENT_ROWS = 3         # rows visible without scrolling
MOUNT_ANIMAL_DY = 240  # name plate -> animal body, 1600x900 frame

# state -> (button name in ui_points, seconds to wait afterwards)
_DISMISS: dict[State, tuple[str, float]] = {
    State.ANNOUNCEMENT: ("announcement_close", 1.5),
    State.LOGIN_ENTER: ("enter_game", 5.0),
    State.CHAR_SELECT: ("char_enter", 10.0),
    State.CUTSCENE: ("cutscene_skip", 2.0),
}


# creation page -> the template of the one button the bot may press there
_NEXT_BTNS = ("char_next_button_en", "char_next_button_th")
_CREATE_PAGES = {State.CHAR_CREATE: _NEXT_BTNS, State.CHAR_CUSTOMIZE: _NEXT_BTNS,
                 State.CHAR_NAME: ("char_name_confirm_en", "char_name_confirm_th")}


class Policy:
    def __init__(self, cfg: BotConfig, clock: Callable[[], float]):
        self._cfg = cfg
        self._clock = clock
        self._prev: State | None = None
        self._deaths: list[float] = []
        self._map_since: float | None = None
        self._unknown_since: float | None = None
        self._backed_out = False
        self._loading_since: float | None = None
        self._last_quest_tap: float | None = None
        self._quest_check_taps = 0
        self._cat_taps: dict[str, int] = {}
        self._gem = SocketGem(cfg)  # D56: separate components, each with its own counters
        self._enh = Enhance(cfg)
        self._lf = LevelFarm(cfg)
        self._qip = QiPlan()
        self._skin_backs = 0
        # D58: class read from the "ตัวละคร" page (once per run; None = unknown, never guessed)
        self.char_class: str | None = None
        self._progress_seen: float | None = None
        self.class_gated: dict[str, int] = {}  # task -> times skipped because the class is unverified
        self._class_tries = 0
        self._class_last: float | None = None
        self._farm_first: float | None = None
        self._char_backs = 0
        self.category_skipped: dict[str, int] = {}  # D55: rows seen while their task is off
        self._strong_last: float | None = None
        self._strong_total = 0
        self._strong_popup_taps = 0
        self._qi_phase = 0
        self._bounty_taps = 0
        self._bounty_cancels = 0
        self._qi_idx = 0
        self._qi_visit = 0
        self._qi_total = 0
        self._guide_repeats = 0
        self._auto_wakes = 0
        self._watch = ProgressWatch(cfg)  # P3 recovery ladder
        self._rung = 0  # rungs of the ladder done in this no-signal episode
        self._recover_times: list[float] = []  # when the ladder restarted the game (last hour)
        self._lock_drags = 0  # across wake <-> lock cycles: only a FARMING screen resets it
        self._unlocked_at: float | None = None
        self._guide_unknown_since: float | None = None
        self._guide_unknown_seen: float | None = None
        self._skills_taps: dict[str, int] = {}
        self._skills_total = 0
        self._jigsaw_since: float | None = None
        self._last_unknown_capture: float | None = None
        self._loadfail_taps = 0
        self._restarts = 0
        self._failing_since: float | None = None
        # EXP dungeon (level gate, D24)
        self._go_taps: list[float] = []
        self._challenge_taps = 0
        self._dungeon_exhausted = False
        self._event_rows_taps = 0
        self._dungeon_since: float | None = None
        self._idle_since: float | None = None  # AUTO_MODE with EXP 0 seen since (farm modes)
        # personal boss (D27)
        self._boss_since: float | None = None  # set at the enter tap / first fight poll
        self._boss_enter_taps = 0
        self._boss_def_unsure = 0
        # auto-equip (D26)
        self._equip_taps: list[float] = []
        self._equip_closes = 0
        # chapter card + skin reward (D28)
        self._chapter_since: float | None = None
        self._skin_taps: list[float] = []
        self._skin_no_button_since: float | None = None
        # promo / event windows (D29): (time, X template or "" for a Back, x, y) per close
        self._promo_closes: list[tuple[float, str, int, int]] = []
        self._last_promo: float | None = None
        self._promo_captured: set[str] = set()  # capture reasons already taken this episode
        self._promo_backs = 0
        # disconnect dialog (D30); one episode lasts until the next FARMING / AUTO_MODE
        self._dc_taps = 0  # confirm taps since the episode start / the last restart
        self._dc_last_tap: float | None = None
        self._dc_no_button_since: float | None = None
        self._dc_maint = False  # the -406 strip was seen in this episode
        self._dc_captured: set[str] = set()
        # reward dialog + offline-reward window (D32)
        self._reward_taps: list[float] = []
        self._reward_no_button_since: float | None = None
        self._offline_claimed = False  # the claim's reward dialog was seen: only the X is left
        self._offline_claimed_at: float | None = None  # time of the claim tap
        self._offline_taps: list[float] = []
        self._cinematic_seen: float | None = None  # last CUTSCENE / CHAPTER_TITLE poll
        self._unknown_cinematic = False  # this unknown episode began right after one
        self._farm_until = 0.0
        self._effect_taps = 0
        self._rep_goto_taps = 0
        self._rep_goto_last: dict[str, float] = {}
        self._rep_taps: dict[str, int] = {}  # per-button presses on this visit of the reputation page
        self._rep_total = 0
        self._arena_probes = 0  # presses of the arena condition's "ไป" this run (cap: arena_challenge_max)
        self._arena_result_taps = 0  # "ออก" presses on this visit of the result screen
        self._arena_challenges = 0  # "ท้าทาย" presses this run (cap: arena_challenge_max)
        self._rep_last_promote = False  # the last reputation press was "เลื่อนขั้น"
        self._use_more_taps = 0
        self._mount_cycles = 0
        self._mount_step = 0  # 0 = next tap picks the animal, 1 = next tap is the choose button
        self._fate_taps = 0  # consecutive faction fate-button taps
        self._quickuse_backs = 0  # Back presses while the popup shows no X and no button
        self._quickuse_taps = 0  # consecutive "ใช้" taps on the quick-use popup
        self._login_taps = 0  # consecutive enter-game taps; any other screen resets it
        self._create_taps: dict[State, int] = {}  # taps per creation page; leaving creation clears it
        self._create_no_button_since: float | None = None
        self._offline_no_claim_since: float | None = None
        self._offline_nomatch_since: float | None = None
        self._offline_captured: set[str] = set()

    @property
    def deaths_in_window(self) -> int:
        self._prune_deaths(self._clock())
        return len(self._deaths)

    def decide(self, snap: Snapshot) -> list[Action]:
        now = self._clock()
        state = snap.state
        prev, self._prev = self._prev, state
        # C4: in game but never on a farming / dungeon / boss screen for a long time: stop with a picture
        # (2026-12-11: two bots tapped empty space on the enhance page for 3.6 h, one alert only)
        if state in _PROGRESS_SCREENS or state in _GAME_DOWN_SCREENS or self._progress_seen is None:
            self._progress_seen = now
        elif (self._cfg.no_progress_halt_s > 0
              and now - self._progress_seen >= self._cfg.no_progress_halt_s):
            return [Capture("no_progress_halt"),
                    Halt(f"no farming, dungeon or boss screen for {int(now - self._progress_seen)} s "
                         f"(now {state.name}): check the screen by hand")]
        if self._guide_unknown_since is not None and self._game_moved_on(snap):
            # an unmapped bubble is only "stuck" while nothing else happens: another screen, or
            # EXP coming in, means the quest goes on and the bubble is just a hint
            self._guide_unknown_since = now
        if state in (State.CUTSCENE, State.CHAPTER_TITLE, State.LOADING):
            self._cinematic_seen = now  # a map change may end in a UI-less fly-over
        if state is not State.MAP_OPEN:
            self._map_since = None
        if state is not State.UNKNOWN:
            self._unknown_since = None
            self._backed_out = False
        if state is not State.LOADING:
            self._loading_since = None
        if state is not State.BOSS_PAGE:
            self._boss_def_unsure = 0
        if state is not State.EQUIP_OFFER:
            self._equip_closes = 0
        if state is not State.CHAPTER_TITLE:
            self._chapter_since = None
        if state is not State.SKIN_REWARD:
            self._skin_no_button_since = None
        if state is not State.PROMO_WINDOW:
            self._promo_captured.clear()  # the next promo window is a new episode
            self._promo_backs = 0
        if state is not State.AUTO_MODE:
            self._auto_wakes = 0
        idle = self._watch.update(snap, now)
        if self._watch.signalled or idle == 0:
            self._rung = 0
        if state is State.FARMING:
            self._lock_drags = 0
        if state is State.LOCK_SCREEN:
            return self._on_lock_screen(snap, now)
        if state is not State.DISCONNECTED:
            self._dc_no_button_since = None
        if state is not State.DUNGEON_RESULT:
            self._reward_no_button_since = None
        if state is not State.OFFLINE_REWARD:
            self._offline_no_claim_since = None
            self._offline_nomatch_since = None
        if state in (State.FARMING, State.AUTO_MODE):  # only a healthy screen ends a failure streak
            self._loadfail_taps = 0
            self._restarts = 0
            self._failing_since = None
            self._offline_claimed = False  # the offline-reward episode is over
            self._offline_claimed_at = None
            self._offline_captured.clear()
        if is_in_game(state):  # D32: any in-game screen means back online: the disconnect episode is over
            self._dc_taps = 0
            self._dc_last_tap = None
            self._dc_maint = False
            self._dc_captured.clear()
        if (state is State.AUTO_MODE and self._quest_mode
                and not self._dungeon_window_active(now)):  # never tap inside the dungeon
            return self._on_idle_continuous_mode(now)
        if state is State.AUTO_MODE:
            if self._farm_idle_expired(snap, now):
                return self._on_idle_continuous_mode(now)
        else:
            self._idle_since = None
        if state is not State.JIGSAW:
            self._jigsaw_since = None
        if state is not State.LOGIN_ENTER:
            self._login_taps = 0
        if state is not State.POPUP_QUICKUSE:
            self._quickuse_taps = 0
            self._quickuse_backs = 0
        if state is not State.CHOICE_REQUIRED:
            self._fate_taps = 0
        if state is not State.USE_MORE:
            self._use_more_taps = 0
        if state not in (State.GEM_PAGE, State.GEM_PICKER):
            self._gem.leave()
        if state is not State.ENHANCE_EFFECT:
            self._effect_taps = 0
        if state not in (State.ENHANCE_PAGE, State.ENHANCE_EFFECT):
            self._enh.leave()
        if state is not State.BOUNTY_PAGE:
            self._bounty_taps = 0
        if state is not State.SKIN_PAGE:
            self._skin_backs = 0
        if state is not State.CHAR_PAGE:
            self._char_backs = 0
        if state not in (State.QI_GUIDE_DIALOG, State.QI_GUIDE_VIEW):
            self._qip.leave()
        if state is not State.BOUNTY_DIALOG:
            self._bounty_cancels = 0
        if state is not State.STRONG_POPUP:
            self._strong_popup_taps = 0
        if state is not State.QI_PAGE:
            self._qi_visit = 0
            self._qi_phase = 0
        if state is not State.ARENA_RESULT:
            self._arena_result_taps = 0
        if state is not State.REPUTATION_PAGE:
            self._rep_taps.clear()
            self._rep_goto_taps = 0
        if state is not State.MOUNT_CHOICE:
            self._mount_cycles = 0
            self._mount_step = 0
        if state not in _CREATE_PAGES:
            self._create_taps.clear()
            self._create_no_button_since = None
        if state is not State.BOT_PAGE:
            self._lf.leave()
        if state not in (State.SKILLS_PAGE, State.GUIDE_HINT):
            self._skills_taps.clear()  # the page was left: a later visit starts a fresh count
        if state is not State.GUIDE_HINT:
            self._guide_repeats = 0
            # An unknown bubble that flickers in and out (FARMING <-> GUIDE_HINT) is one episode:
            # forget it only after it stayed away for a full grace period.
            seen = self._guide_unknown_seen
            if seen is None or now - seen >= self._cfg.guide_unknown_grace_s:
                self._guide_unknown_since = None
                self._guide_unknown_seen = None

        if state is State.DEAD:
            if self._boss_window_active(now):
                # Dying in the boss fight: never walk back in on our own (D27).
                self._boss_since = None
                return [Capture("boss_death"),
                        Halt("died in the personal boss fight: check the character by hand")]
            self._dungeon_since = None  # death ends the run; death handling is unchanged
            self._boss_since = None

        if state is State.IN_DUNGEON:
            return self._on_in_dungeon(now)
        if state is State.DUNGEON_RESULT:
            self._dungeon_since = None
            self._go_taps.clear()
            self._challenge_taps = 0
            self._dungeon_exhausted = False
            self._event_rows_taps = 0
            return self._on_reward_dialog(snap, now)
        if state is State.OFFLINE_REWARD:
            return self._on_offline_reward(snap, now)
        if state is State.DUNGEON_PAGE:
            return self._on_dungeon_page(now)
        if state is State.EQUIP_OFFER:
            return self._on_equip_offer(snap, now)
        if state is State.CHAPTER_TITLE:
            return self._on_chapter_title(now)
        if state is State.SKIN_REWARD:
            return self._on_skin_reward(snap, now)
        if state is State.PROMO_WINDOW:
            return self._on_promo_window(snap, now)
        if state is State.IN_BOSS_FIGHT:
            return self._on_in_boss_fight(now)
        if state is State.BOSS_RESULT:
            self._boss_since = None
            self._boss_enter_taps = 0
            return [Tap(*self._cfg.point("boss_result_exit"), label="boss_result_exit"), Wait(2.0)]
        if state is State.BOSS_PAGE:
            return self._on_boss_page(snap, now)
        if state in _CREATE_PAGES:
            return self._on_char_create(state, snap, now)
        if state is State.LOGIN_ENTER:
            # The enter-game point is a remembered coordinate; if the screen never leaves the
            # login state (e.g. a dialog in another language covers it) stop instead of looping.
            if self._login_taps >= self._cfg.login_max_taps:
                return [Capture("login_stuck"),
                        Halt(f"the login screen stayed after {self._cfg.login_max_taps} enter-game "
                             "taps: look at the capture (a dialog or another language?)")]
            self._login_taps += 1
        if state is State.POPUP_QUICKUSE:
            use = snap.matches.get("quickuse_use_button")
            if (use is not None and self._cfg.quickuse_use
                    and self._quickuse_taps < self._cfg.quickuse_use_max):
                self._quickuse_taps += 1
                return [Tap(use.x, use.y, label="quickuse_use"), Wait(1.5)]
            # D24: close it with the X found on this frame, never a remembered point
            close = snap.matches.get("quickuse_close_x")
            if close is not None:
                return [Tap(close.x, close.y, label="quickuse_close"), Wait(1.0)]
            self._quickuse_backs += 1
            if self._quickuse_backs > 3:
                return [Capture("quickuse_no_button"),
                        Halt("the quick-use popup shows no X and no use button: look at the capture")]
            return [Back(), Wait(1.0)]
        if state in _DISMISS:
            button, wait = _DISMISS[state]
            return [Tap(*self._cfg.point(button), label=button), Wait(wait)]
        if state is State.NOT_RUNNING:
            return [StartApp(), Wait(GAME_LAUNCH_WAIT_S)]
        if state is State.LOAD_FAILED:
            return self._on_load_failed(now)
        if state is State.DEAD:
            return self._on_dead(now, new_death=prev is not State.DEAD)
        if state is State.CHOICE_REQUIRED:
            # the game asks "ยืนยัน?" after the fate button: confirm it (same tap cap)
            fate = (snap.matches.get("faction_confirm_button")
                    or snap.matches.get("faction_fate_button"))
            if (fate is not None and self._cfg.faction_fate
                    and self._fate_taps < self._cfg.faction_fate_max):
                self._fate_taps += 1
                return [Tap(fate.x, fate.y, label="faction_fate"), Wait(3.0)]
            # Permanent in-game choices (faction etc.) are the user's call, never the bot's.
            return [Capture("choice_required"),
                    Halt("a permanent choice screen is open: choose by hand, then restart the bot")]
        if state is State.QUIT_CONFIRM:
            # Always "keep playing" (left button); the bot must never exit the game by tapping.
            return [Tap(*self._cfg.point("quit_cancel"), label="quit_cancel"), Wait(1.0)]
        if state is State.GUIDE_HINT:
            return self._on_guide_hint(snap, now)
        if state is State.JIGSAW:
            # Puzzle screens are the user's to solve. Never Back out of it either: the quest just
            # reopens it (that was the 30-in-90 menu loop).
            # 2026-12-02: left alone, the game solves the quest jigsaw by itself, so wait without
            # touching anything; halt only if it stays open past jigsaw_wait_s.
            if self._jigsaw_since is None:
                self._jigsaw_since = now
                return [Capture("jigsaw"), Wait(5.0)]
            if now - self._jigsaw_since >= self._cfg.jigsaw_wait_s:
                return [Capture("jigsaw_stuck"),
                        Halt("a jigsaw puzzle stayed open: solve it by hand, then restart the bot")]
            return [Wait(5.0)]
        if state is State.TAP_TO_CONTINUE:
            if self._rep_last_promote:  # the promotion went through: the press cap restarts for the next rank
                self._rep_total = 0
                self._rep_goto_last.clear()
                self._rep_last_promote = False
            hint = snap.matches.get("tap_close_blank_text")  # the game names the empty area
            if hint is not None:
                return [Tap(hint.x, hint.y, label="tap_close_blank"), Wait(1.5)]
            return [Tap(*self._cfg.point("tap_continue"), label="tap_continue"), Wait(1.5)]
        if state is State.SKILLS_PAGE:
            return self._on_skills_page(snap)
        if state is State.BOT_PAGE:
            return self._lf.on_page(snap)
        if state is State.REPUTATION_PAGE:
            return self._on_reputation(snap, now)
        if state is State.ARENA_PAGE:
            return self._on_arena(snap)
        if state is State.ARENA_RESULT:
            return self._on_arena_result(snap)
        if state is State.GEM_PAGE:
            return self._gem.on_page(snap) if self._quest_mode else [Back(), Wait(1.5)]
        if state is State.GEM_PICKER:
            return self._gem.on_picker(snap) if self._quest_mode else [Back(), Wait(1.5)]
        if state is State.ENHANCE_EFFECT:
            return self._on_enhance_effect(snap)
        if state is State.ENHANCE_PAGE:
            return self._enh.on_page(snap) if self._quest_mode else [Back(), Wait(1.5)]
        if state is State.BOUNTY_PAGE:
            return self._on_bounty_page(snap)
        if state is State.BOUNTY_DIALOG:
            return self._on_bounty_dialog(snap)
        if state is State.CHAR_PAGE:
            if snap.char_class is not None:
                self.char_class = snap.char_class
            self._char_backs += 1
            if self._char_backs > 4:
                return [Capture("char_page_stuck"), Halt("the character page does not close with Back: check by hand")]
            return [Back(), Wait(1.5)]
        if state is State.SKIN_PAGE:
            self._skin_backs += 1
            if self._skin_backs > 4:
                return [Capture("skin_page_stuck"), Halt("the skin page does not close with Back: check by hand")]
            return [Back(), Wait(1.5)]
        if state is State.QI_GUIDE_DIALOG:
            return self._qip.on_dialog(snap)
        if state is State.QI_GUIDE_VIEW:
            return self._qip.on_view(snap)
        if state is State.STRONG_POPUP:
            return self._on_strong_popup(snap)
        if state is State.QI_PAGE:
            return self._on_qi_page(snap, now)
        if state is State.MENU_SCREEN:
            # Menus open on their own after rewards. Closing is the safe default; the bot never
            # taps inside (no accidental buying/equipping). Auto-equip is a separate decision.
            return [Back(), Wait(1.5)]
        if state is State.EVENT_POPUP:
            if self._quest_mode:
                return self._on_event_go(snap, now)
            return self._close_event_popup(snap)
        if state is State.MOUNT_CHOICE:
            return self._on_mount_choice(snap)
        if state is State.USE_MORE:
            ok = snap.matches.get("faction_confirm_button")
            if ok is None:
                return []
            if self._use_more_taps >= self._cfg.use_more_max:
                return [Capture("use_more_stuck"),
                        Halt("the use-more dialog stayed after its confirm taps: look at the capture")]
            self._use_more_taps += 1
            return [Tap(ok.x, ok.y, label="use_more_confirm"), Wait(1.5)]
        if state is State.QUEST_DETAIL:
            return self._on_quest_detail(snap)
        if state is State.BOSS_PROMPT:
            return self._on_boss_prompt(snap)
        if state is State.FARMING:
            ladder = self._recover_ladder(idle, now)
            if ladder:
                return ladder
            return self._on_farming(now, snap)
        if state is State.MAP_OPEN:
            return self._on_map_open(now)
        if state is State.UNKNOWN:
            return self._on_unknown(now)
        if state is State.LOADING:
            return self._on_loading(now)
        if state is State.DISCONNECTED:
            return self._on_disconnected(snap, now)
        if state is State.CHALLENGE:
            # Never attempt to solve a human check; stop and let the user do it.
            return [Capture("challenge"),
                    Halt("challenge screen detected: solve it manually, then restart the bot")]
        # FARMING and AUTO_MODE (the game's own continuous mode: healthy, never tap it).
        # STALLED is handled in the stall/farming work (plan task 7).
        return []

    # ---- handlers ----------------------------------------------------------------

    @property
    def _quest_mode(self) -> bool:
        return self._cfg.mode == "quest"

    def _on_lock_screen(self, snap: Snapshot, now: float) -> list[Action]:
        """The game's lock screen (a tap does not wake it): drag the key it shows upwards. Only the
        quest mode does this (the farm modes treat continuous mode as healthy), never inside a
        dungeon or boss fight, and at most LOCK_DRAG_MAX times until a FARMING screen is seen."""
        if not self._quest_mode or self._dungeon_window_active(now):
            return []
        key = snap.matches.get("lock_icon")
        if key is None:
            return []
        self._lock_drags += 1
        if self._lock_drags > LOCK_DRAG_MAX:
            return [Capture("lock_stuck"),
                    Halt("dragging the lock key does not bring the game back: check by hand")]
        self._unlocked_at = now
        return [Swipe(key.x, key.y, key.x, key.y - LOCK_DRAG_UP, 500, label="lock_drag"), Wait(3.0)]

    def _recover_ladder(self, idle: float, now: float) -> list[Action]:
        """P3: nothing real moved for T, 2T, 3T seconds (T = notify_no_signal_s): Capture, then Back,
        then restart the game. Off by default; quest mode and the FARMING screen only; never in a
        dungeon / boss window; at most progress_recover_max_per_h restarts an hour, then halt."""
        cfg = self._cfg
        if not cfg.progress_recover or not self._quest_mode or self._dungeon_window_active(now):
            return []
        t = cfg.notify_no_signal_s
        rung = int(idle // t)
        if rung <= self._rung:
            return []
        self._rung = min(rung, 3)
        if rung == 1:
            return [Capture("no_signal")]
        if rung == 2:
            return [Back(), Wait(1.5)]
        self._recover_times = [x for x in self._recover_times if now - x < 3600.0]
        if len(self._recover_times) >= cfg.progress_recover_max_per_h:
            return [Capture("no_signal_gave_up"),
                    Halt("no sign of progress and the restart budget of this hour is spent: look by hand")]
        self._recover_times.append(now)
        self._watch.reset()
        self._rung = 0
        return [Capture("no_signal_restart"), *self._restart(now)]

    def _on_idle_continuous_mode(self, now: float) -> list[Action]:
        """The game drops into its dimmed "continuous mode" when nothing is touched for a while
        (EXP 0/min). That is fine for farming modes, but in quest mode it freezes the quest, so a
        single tap on the field wakes it."""
        self._auto_wakes += 1
        if self._auto_wakes > AUTO_WAKE_MAX:
            return [Capture("auto_mode_stuck"),
                    Halt("tapping the screen does not leave continuous mode: check by hand")]
        if self._unlocked_at is not None and now - self._unlocked_at < UNLOCK_EXIT_S:
            # the lock screen was just dragged away: the continuous-mode page under it is left by a
            # plain tap on the field (a wake_tap would bring the lock screen back)
            self._unlocked_at = None
            return [Tap(*self._cfg.point("unlock_leave_tap"), label="unlock_leave"), Wait(1.5)]
        if not self._quest_mode:  # farm modes: a plain wake tap, never the lock drag (continuous mode is healthy there)
            return [Tap(*self._cfg.point("wake_tap"), label="wake_tap"), Wait(1.5)]
        # Quest mode: the tap shows the lock key for only ~2.9 s and the bot's next frame arrives after it
        # is gone (box41 looped wake <-> page behind it, 2026-12-10), so the key's spot is dragged blind.
        self._lock_drags += 1  # shared with _on_lock_screen: only a FARMING screen resets it
        if self._lock_drags > LOCK_DRAG_MAX:
            return [Capture("lock_stuck"),
                    Halt("waking the game and dragging the lock key does not bring it back: check by hand")]
        self._unlocked_at = now
        kx, ky = self._cfg.point("lock_key")
        return [Tap(*self._cfg.point("wake_tap"), label="wake_tap"), Wait(LOCK_KEY_WAIT_S),
                Swipe(kx, ky, kx, ky - LOCK_DRAG_UP, 500, label="lock_drag_blind"), Wait(2.0)]

    def _farm_idle_expired(self, snap: Snapshot, now: float) -> bool:
        """Farm modes (opt-in, D25): continuous mode that has shown EXP 0 for auto_idle_wake_s
        means the character stands idle, so one tap wakes it. An unsure reading (no box, or a
        value not yet confirmed) neither starts nor resets the timer; EXP > 0 resets it."""
        wait = self._cfg.auto_idle_wake_s
        if wait <= 0 or self._quest_mode or self._dungeon_window_active(now):
            self._idle_since = None
            return False
        exp = snap.exp.exp_per_min if snap.exp is not None else None
        if exp is None:
            return False
        if exp > 0:
            self._idle_since = None
            return False
        if self._idle_since is None:
            self._idle_since = now
        if now - self._idle_since < wait:
            return False
        self._idle_since = now  # wait a full period before the next tap
        return True

    @staticmethod
    def _game_moved_on(snap: Snapshot) -> bool:
        if snap.state not in (State.FARMING, State.GUIDE_HINT, State.UNKNOWN, State.AUTO_MODE):
            return True
        exp = snap.exp.exp_per_min if snap.exp is not None else None
        return exp is not None and exp > 0

    def _on_guide_hint(self, snap: Snapshot, now: float) -> list[Action]:
        """Quest mode follows the game's own tutorial pointer ("แตะวิชายุทธ์", ...)."""
        if not self._quest_mode:
            # level mode: a tip bubble is not an instruction; keep choosing the farm spot
            return self._on_farming(now, snap) if self._cfg.mode == "level" else []
        if any(f"guide_text:{c}" in snap.matches for c in GUIDE_TIPS):
            # a known tip: not a stop and not a target (no Capture, no grace timer)
            self._guide_unknown_since = None
            self._guide_unknown_seen = None
            return self._on_farming(now)
        self._guide_repeats += 1
        if self._guide_repeats > self._cfg.guide_max_repeats:
            return [Capture("guide_stuck"),
                    Halt(f"the same guide bubble was tapped {self._cfg.guide_max_repeats} times "
                         "without progress: check the screen by hand")]
        # The bubble only *names* the button to press ("แตะวิชายุทธ์" = tap Skills); it is not
        # tappable and the icon beside it is not necessarily the target. Act only on bubble
        # texts we have mapped; never guess for an unknown one.
        for text, point in GUIDE_TARGETS.items():
            if text in snap.matches:
                return self._guide_press(point)
        for cls, point in GUIDE_CLASS_TARGETS.items():
            if f"guide_text:{cls}" in snap.matches:
                return self._guide_press(point)
        # Unknown text: often just a tip ("ใช้ยันต์ดินทิพย์สามารถวาร์ปรวดเร็วได้"), so do not stop
        # at once. Keep a picture, carry on with the quest panel, and halt only if it stays.
        self._guide_repeats = 0  # repeat guard is for mapped bubbles; unknown ones use the grace
        if (self._guide_unknown_seen is not None
                and now - self._guide_unknown_seen >= self._cfg.guide_unknown_grace_s):
            self._guide_unknown_since = None  # it was gone for a full grace period: new episode
        self._guide_unknown_seen = now
        if self._guide_unknown_since is None:
            self._guide_unknown_since = now
            return [Capture("guide_unknown"), *self._on_farming(now)]
        if now - self._guide_unknown_since >= self._cfg.guide_unknown_grace_s:
            return [Capture("guide_unknown_stuck"),
                    Halt("an unknown guide bubble stayed open: add its text template to "
                         "GUIDE_TARGETS (see captures/)")]
        return self._on_farming(now)

    def _guide_press(self, point: str) -> list[Action]:
        """Press the button a guide bubble names. The skills page is class-gated (D58): when the read
        class is unverified for it, the page would only be left again and the bubble would send the bot
        back for ever, so stop with a clear reason instead of looping."""
        if point == "skills_button" and not self._task_on("skills"):
            return [Capture("guide_skills_class_unverified"),
                    Halt(f"the game's tutorial wants the skills page but skills are not verified for class "
                         f"{self.char_class}: do that step by hand, or verify the class (bot/classes.py)")]
        return [Tap(*self._cfg.point(point), label=point), Wait(2.0)]

    # offsets from a red dot to the centre of what it marks (measured on the real page, 1600x900)
    _SKILLS_STEPS = (("red_dot_tab_2", -60, 21), ("red_dot_tab", -60, 21), ("red_dot_slot", -44, 44),
                     ("skill_train_button", 0, 0))
    _SKILLS_TRIES = 2        # presses of one target per visit of the page
    _SKILLS_TOTAL_MAX = 30   # presses over the whole run: the quest is one-off, more means a loop

    def _on_skills_page(self, snap: Snapshot) -> list[Action]:
        """Quest mode: follow the game's red dots on the skills page: support tab -> the slot that
        can be trained -> "ฝึกปรือ"; nothing left to press -> Back. Every tap is placed from a
        dot/template matched in this frame; a target that keeps being pressed without the page
        changing stops the bot (no endless loop)."""
        if not self._quest_mode or not self._task_on("skills"):
            return [Back(), Wait(1.5)]
        for name, dx, dy in self._SKILLS_STEPS:
            if name == "red_dot_tab" and "red_dot_tab_2" in snap.matches:
                continue  # both tabs have a dot: the left one is already selected, the quest wants the right
            m = snap.matches.get(name)
            # a tab keeps its red dot after it is pressed: each target gets two tries per visit,
            # then the next step is taken (never starve the later steps)
            if m is None or self._skills_taps.get(name, 0) >= self._SKILLS_TRIES:
                continue
            self._skills_total += 1
            if self._skills_total > self._SKILLS_TOTAL_MAX:
                return [Capture("skills_page_stuck"),
                        Halt("skills page pressed again and again without progress: "
                             "check the screen by hand")]
            self._skills_taps[name] = self._skills_taps.get(name, 0) + 1
            return [Tap(m.x + dx, m.y + dy, label=name), Wait(2.0)]
        return [Back(), Wait(1.5)]

    def _dungeon_window_active(self, now: float) -> bool:
        """Inside / just after a dungeon or a boss fight: the quest panel is not reachable and
        nothing may be tapped to "wake" the screen (the in-fight exit button is a Back away)."""
        s = self._dungeon_since
        return (s is not None and now - s < self._cfg.dungeon_max_s) or self._boss_window_active(now)

    def _boss_window_active(self, now: float) -> bool:
        s = self._boss_since
        return s is not None and now - s < self._cfg.boss_fight_max_s

    def _close_event_popup(self, snap: Snapshot) -> list[Action]:
        m = snap.matches.get("event_popup_close")
        x, y = (m.x, m.y) if m else self._cfg.point("event_popup_close")
        return [Tap(x, y, label="event_popup_close"), Wait(1.5)]

    def _on_event_go(self, snap: Snapshot, now: float) -> list[Action]:
        """Quest mode: the level-up activity popup's first row is the EXP dungeon: tap its Go.
        Loops (dungeon used up, popup comes back) are cut by the Go guard, then we stop."""
        m = snap.matches.get("event_go_button")
        if m is None:
            # Promo banners (shop/lottery ads) share this popup's X but have no level-up Go
            # button; never tap a remembered Go point on them: just close the ad.
            return self._close_event_popup(snap)
        window = self._cfg.event_go_window_s
        self._go_taps = [t for t in self._go_taps if now - t < window]
        self._go_taps.append(now)
        if self._dungeon_exhausted:
            # The dungeon row is gone; the popup lists other level-up activities (bounty board, guide
            # quests, side quests), 150 px apart. Press their "ไป" in turn; only a few full rounds
            # of that without the popup ever going away end in a halt.
            n = self._event_rows_taps
            if n >= self._cfg.event_rows_max:
                return [Capture("level_gate_stuck"),
                        Halt("level gate: every level-up activity was tried "
                             f"{self._cfg.event_rows_max} times: farm by hand")]
            self._event_rows_taps += 1
            return [Tap(m.x, m.y + EVENT_ROW_PITCH * (n % EVENT_ROWS), label="event_go_row"), Wait(2.5)]
        if len(self._go_taps) > self._cfg.event_go_max:
            return [Capture("level_gate_stuck"),
                    Halt("level gate: EXP dungeon used up / popup loops — farm by hand")]
        return [Tap(m.x, m.y, label="event_go"), Wait(2.0)]

    @staticmethod
    def _button(snap: Snapshot, name: str):
        """The match of a button template, or None (also for one right of REWARD_MAX_X)."""
        m = snap.matches.get(name)
        return m if m is not None and m.x <= REWARD_MAX_X else None

    def _on_reward_dialog(self, snap: Snapshot, now: float) -> list[Action]:
        """D32: any "ยินดีด้วยได้รับ" reward dialog. The ONLY tap is the position of its own
        button ("ยืนยัน", else "ปิด") matched in this very frame: never a remembered point, never
        Back. No button = no tap (halt after reward_no_button_s); a loop is cut by a tap guard."""
        cfg = self._cfg
        claimed_at = self._offline_claimed_at
        if claimed_at is not None and now - claimed_at <= OFFLINE_RESULT_WAIT_S:
            self._offline_claimed = True  # this is the offline claim's reward dialog
        button = next((m for m in (self._button(snap, n) for n in REWARD_BUTTONS)
                       if m is not None), None)
        if button is None:
            if self._reward_no_button_since is None:
                self._reward_no_button_since = now
            if now - self._reward_no_button_since >= cfg.reward_no_button_s:
                return [Capture("reward_no_button"),
                        Halt("a reward dialog is open but none of its buttons was found: "
                             "check the screen by hand")]
            return []
        self._reward_no_button_since = None
        self._reward_taps = [t for t in self._reward_taps if now - t < cfg.reward_window_s]
        if len(self._reward_taps) >= cfg.reward_max_taps:
            return [Capture("reward_loop"),
                    Halt(f"the reward dialog was answered {len(self._reward_taps)} times within "
                         f"{cfg.reward_window_s:.0f}s and is still open: check by hand")]
        self._reward_taps.append(now)
        return [Tap(button.x, button.y, label="reward_button"), Wait(2.0)]

    def _offline_guard(self, now: float) -> bool:
        """True when one more tap would exceed offline_max_taps within the guard window."""
        self._offline_taps = [t for t in self._offline_taps if now - t < OFFLINE_GUARD_WINDOW_S]
        return len(self._offline_taps) >= self._cfg.offline_max_taps

    def _offline_halt(self) -> list[Action]:
        return [Capture("offline_loop"),
                Halt(f"{self._cfg.offline_max_taps} taps within {OFFLINE_GUARD_WINDOW_S:.0f}s on "
                     "the offline-reward window and it is still open: check by hand")]

    def _on_offline_reward(self, snap: Snapshot, now: float) -> list[Action]:
        """D32: the "บอท" offline-reward window. Taps, all at positions matched in this frame:
        its "รับ" once (the reward dialog that follows is answered by the reward handler), then
        ONLY the window's matched round-gold X. Never the paid "ไปเปิดใช้ >>" link, never a
        remembered point, never Back; nothing matched = no tap (halt after offline_no_button_s)."""
        cfg = self._cfg
        if self._dungeon_window_active(now):
            if "offline_in_dungeon" in self._offline_captured:
                return []
            self._offline_captured.add("offline_in_dungeon")
            return [Capture("offline_in_dungeon")]
        if (self._offline_claimed_at is not None and not self._offline_claimed
                and now - self._offline_claimed_at >= OFFLINE_RESULT_WAIT_S):
            self._offline_claimed_at = None  # no reward dialog followed: the claim may be retried
        claim = self._button(snap, "offline_claim_button")
        close = snap.matches.get("promo_close_dialog")
        if claim is not None:
            self._offline_no_claim_since = None
        elif self._offline_no_claim_since is None:
            self._offline_no_claim_since = now

        if not self._offline_claimed and claim is not None:
            self._offline_nomatch_since = None
            if self._offline_claimed_at is not None:
                return []  # claimed a moment ago: wait for the reward dialog
            if self._offline_guard(now):
                return self._offline_halt()
            self._offline_taps.append(now)
            self._offline_claimed_at = now
            return [Tap(claim.x, claim.y, label="offline_claim"), Wait(2.0)]

        ready = self._offline_claimed or (
            self._offline_no_claim_since is not None
            and now - self._offline_no_claim_since >= cfg.offline_no_button_s)
        if close is None:
            if claim is None or self._offline_claimed:  # nothing we may tap is on screen
                if self._offline_nomatch_since is None:
                    self._offline_nomatch_since = now
                if now - self._offline_nomatch_since >= cfg.offline_no_button_s:
                    return [Capture("offline_no_button"),
                            Halt("the offline-reward window is open but no button/close-X was "
                                 "found: close it by hand")]
            return []
        self._offline_nomatch_since = None
        if not ready:
            return []
        if self._offline_guard(now):
            return self._offline_halt()
        self._offline_taps.append(now)
        return [Tap(close.x, close.y, label="offline_close"), Wait(1.5)]

    def _on_dungeon_page(self, now: float) -> list[Action]:
        if not self._quest_mode:
            return [Tap(*self._cfg.point("dungeon_page_back"), label="dungeon_page_back"),
                    Wait(1.5)]
        if self._challenge_taps >= self._cfg.dungeon_challenge_max_taps:
            # Challenged repeatedly and never got in: the dungeon is used up for today.
            self._dungeon_exhausted = True
            self._challenge_taps = 0
            self._dungeon_since = None
            return [Tap(*self._cfg.point("dungeon_page_back"), label="dungeon_page_back"),
                    Wait(1.5)]
        self._challenge_taps += 1
        self._dungeon_since = now
        return [Tap(*self._cfg.point("dungeon_challenge"), label="dungeon_challenge"), Wait(5.0)]

    def _on_in_dungeon(self, now: float) -> list[Action]:
        """Never tap in here: the top-right "ออก" button leaves the dungeon."""
        self._challenge_taps = 0
        if self._dungeon_since is None:
            self._dungeon_since = now
        if now - self._dungeon_since > self._cfg.dungeon_max_s:
            return [Capture("dungeon_overrun"),
                    Halt(f"the dungeon has run longer than {self._cfg.dungeon_max_s:.0f}s: "
                         "check the screen by hand")]
        return []

    def _on_boss_page(self, snap: Snapshot, now: float) -> list[Action]:
        """Quest mode enters the personal boss only when our DEF reaches the recommended DEF
        (+ margin), read twice in a row; an unreadable DEF never leads to a tap."""
        cfg = self._cfg
        if not self._quest_mode:
            return [Tap(*cfg.point("boss_page_back"), label="boss_page_back"), Wait(1.5)]
        rec, cur = snap.boss_def if snap.boss_def is not None else (None, None)
        if rec is None or cur is None:
            self._boss_def_unsure += 1
            if self._boss_def_unsure >= cfg.boss_def_unsure_max:
                return [Capture("boss_def_unsure"),
                        Halt(f"the boss page's DEF numbers were unreadable for "
                             f"{self._boss_def_unsure} polls: check by hand "
                             "(only digits 1, 4, 7, 8 have templates, see D27)")]
            return []
        self._boss_def_unsure = 0
        if cur < rec + cfg.boss_def_margin:
            return [Capture("boss_def_low"),
                    Halt(f"DEF {cur} is below the recommended {rec} (+ margin "
                         f"{cfg.boss_def_margin}): do not fight the boss yet")]
        if self._boss_enter_taps >= cfg.boss_enter_max_taps:
            return [Capture("boss_enter_stuck"),
                    Halt(f"tapped enter {self._boss_enter_taps} times without reaching the "
                         "boss fight: check by hand")]
        self._boss_enter_taps += 1
        self._boss_since = now
        return [Tap(*cfg.point("boss_enter"), label="boss_enter"), Wait(5.0)]

    def _on_in_boss_fight(self, now: float) -> list[Action]:
        """Never tap in here: the top-right "ออก" button abandons the fight."""
        self._boss_enter_taps = 0
        if self._boss_since is None:
            self._boss_since = now
        if now - self._boss_since > self._cfg.boss_fight_max_s:
            return [Capture("boss_overrun"),
                    Halt(f"the boss fight has run longer than {self._cfg.boss_fight_max_s:.0f}s: "
                         "check the screen by hand")]
        return []

    def _on_char_create(self, state: State, snap: Snapshot, now: float) -> list[Action]:
        """Character creation (English UI): accept what the game preselected (its REC class, the
        gender and the random name) and press the page's own button where its template matched:
        never a remembered point (the "Next Step" button moves between pages), never Cancel."""
        cfg = self._cfg
        if not cfg.char_create_auto:
            return [Capture("char_create_manual"),
                    Halt("a character-creation page is open and char_create_auto is off: "
                         "create the character by hand, then restart the bot")]
        btn = next((snap.matches[n] for n in _CREATE_PAGES[state] if n in snap.matches), None)
        if btn is None:
            if self._create_no_button_since is None:
                self._create_no_button_since = now
            if now - self._create_no_button_since > cfg.char_create_no_button_s:
                return [Capture("char_create_no_button"),
                        Halt("a character-creation page is open but its button was not found: "
                             "check the screen by hand")]
            return []
        self._create_no_button_since = None
        taps_here = self._create_taps.get(state, 0)
        if taps_here >= cfg.char_create_max_taps:
            return [Capture("char_create_stuck"),
                    Halt(f"a character-creation page stayed after {taps_here} taps: "
                         "check the screen by hand (name taken? a dialog?)")]
        self._create_taps[state] = taps_here + 1
        return [Tap(btn.x, btn.y, label="char_create_next"), Wait(3.0)]

    def _on_equip_offer(self, snap: Snapshot, now: float) -> list[Action]:
        """D26: tap the game's own "ใส่อุปกรณ์ทันที" where its template matched (never a
        remembered point, never the bag); loops are cut by closing the popup with its X."""
        cfg = self._cfg
        self._equip_taps = [t for t in self._equip_taps if now - t < cfg.equip_window_s]
        btn = snap.matches.get("equip_offer_button")
        if cfg.auto_equip and btn is not None and len(self._equip_taps) < cfg.equip_max_taps:
            self._equip_taps.append(now)
            return [Tap(btn.x, btn.y, label="equip_now"), Wait(2.0)]
        if self._equip_closes >= cfg.equip_offer_close_max:
            return [Capture("equip_offer_stuck"),
                    Halt(f"the equipment popup stayed open after {self._equip_closes} closes: "
                         "check the screen by hand")]
        self._equip_closes += 1
        m = snap.matches.get("equip_offer_close")
        x, y = (m.x, m.y) if m else cfg.point("equip_offer_close")
        return [Tap(x, y, label="equip_offer_close"), Wait(1.5)]

    def _on_chapter_title(self, now: float) -> list[Action]:
        """D28: the "บทที่ N" card goes away by itself (~5 s): never tap, never Back."""
        if self._chapter_since is None:
            self._chapter_since = now
        if now - self._chapter_since > self._cfg.chapter_title_max_s:
            return [Capture("chapter_title_stuck"),
                    Halt(f"the chapter title card stayed longer than "
                         f"{self._cfg.chapter_title_max_s:.0f}s: check the screen by hand")]
        return []

    def _on_skin_reward(self, snap: Snapshot, now: float) -> list[Action]:
        """D28: acknowledge the new-weapon-skin reward by tapping its "ยืนยัน" button where the
        template matched (never a remembered point); no match = no tap. Loops are cut by a guard."""
        cfg = self._cfg
        btn = snap.matches.get("skin_reward_button")
        if btn is None:
            # Title seen but no button: never guess a tap, but do not hang silently forever.
            if self._skin_no_button_since is None:
                self._skin_no_button_since = now
            if now - self._skin_no_button_since > cfg.skin_reward_window_s:
                return [Capture("skin_reward_no_button"),
                        Halt("the new-skin reward screen is open but its confirm button was "
                             "not found: check the screen by hand")]
            return []
        self._skin_no_button_since = None
        self._skin_taps = [t for t in self._skin_taps if now - t < cfg.skin_reward_window_s]
        if len(self._skin_taps) >= cfg.skin_reward_max_taps:
            return [Capture("skin_reward_stuck"),
                    Halt(f"the skin reward was confirmed {len(self._skin_taps)} times within "
                         f"{cfg.skin_reward_window_s:.0f}s and is still open: check by hand")]
        self._skin_taps.append(now)
        return [Tap(btn.x, btn.y, label="skin_reward_confirm"), Wait(2.0)]

    def _capture_once(self, reason: str) -> list[Action]:
        """A Capture for this promo episode, only the first time `reason` is seen in it."""
        if reason in self._promo_captured:
            return []
        self._promo_captured.add(reason)
        return [Capture(reason)]

    def _promo_halt(self, reason: str, why: str) -> list[Action]:
        return [Capture(reason), Halt(why)]

    def _on_promo_window(self, snap: Snapshot, now: float) -> list[Action]:
        """D29: a shop/event/reward window. The ONLY thing ever tapped is the close-X where its
        template matched this very frame: never a remembered point, never a button or row of the
        window ("ไป", "รับ", "เปิด US$..", "ซื้อ"). No X = no tap."""
        cfg = self._cfg
        self._last_promo = now
        if self._dungeon_window_active(now):
            # A match here is a false positive on the in-fight "ออก": keep a picture, tap nothing.
            return self._capture_once("promo_in_dungeon")
        out: list[Action] = []
        if any(n in snap.matches for n in PROMO_MONEY):
            out += self._capture_once("promo_purchase")  # a paid offer: look at it later
        self._promo_closes = [c for c in self._promo_closes
                              if now - c[0] < cfg.promo_chain_window_s]
        if len(self._promo_closes) + 1 > cfg.promo_chain_max:
            return out + self._promo_halt(
                "promo_chain", f"{len(self._promo_closes)} promo closes within "
                f"{cfg.promo_chain_window_s:.0f}s (limit {cfg.promo_chain_max}): check by hand")
        name = next((n for n in PROMO_X if n in snap.matches), None)
        if name is None:
            if self._promo_backs >= cfg.promo_back_max:
                return out + self._promo_halt(
                    "promo_no_close", "a promo window is open but no close button was found: "
                    "close it by hand")
            self._promo_backs += 1
            self._promo_closes.append((now, "", 0, 0))
            return out + [Back(), Wait(cfg.promo_close_wait_s)]
        m = snap.matches[name]
        run = 1  # taps in a row on the same X (same template, within 10 px), this one included
        for _, n, x, y in reversed(self._promo_closes):
            if n == name and abs(x - m.x) <= 10 and abs(y - m.y) <= 10:
                run += 1
            else:
                break
        if run > cfg.promo_same_close_max:
            return out + self._promo_halt(
                "promo_same_close", f"the same close button was tapped {run - 1} times in a row "
                "and the window is still open: check by hand")
        self._promo_closes.append((now, name, m.x, m.y))
        return out + [Tap(m.x, m.y, label="promo_close"), Wait(cfg.promo_close_wait_s)]

    def _task_on(self, name: str) -> bool:
        """cfg.task_on plus the D58 class gate (a class read from the game that the task is not verified for)."""
        if not self._cfg.task_on(name):
            return False
        if task_allowed_for_class(name, self.char_class):
            return True
        self.class_gated[name] = self.class_gated.get(name, 0) + 1
        return False

    _CLASS_SETTLE_S = 20.0   # D58: HUD must have been up this long before the page is opened
    _CLASS_RETRY_S = 45.0
    _CLASS_TRIES = 5   # fresh4 2026-12-11: popups ate the first two tries, the third read it

    def _maybe_read_class(self, now: float) -> list[Action]:
        """D58: open the "ตัวละคร" page (HUD menu "เพิ่มเติม" -> icon) once to read the class; read-only.
        Try 1 and 3 open the menu first; try 2 assumes the menu is already open. Gives up quietly."""
        if (not self._cfg.read_char_class or self.char_class is not None
                or self._class_tries >= self._CLASS_TRIES):
            return []
        if self._farm_first is None:
            self._farm_first = now
        if (now - self._farm_first < self._CLASS_SETTLE_S or self._dungeon_window_active(now)
                or (self._last_promo is not None and now - self._last_promo < self._cfg.promo_settle_s)
                or (self._class_last is not None and now - self._class_last < self._CLASS_RETRY_S)):
            return []
        self._class_tries += 1
        self._class_last = now
        icon = [Tap(*self._cfg.point("char_button"), label="char_page_icon"), Wait(3.0)]
        if self._class_tries == 2:
            return icon
        return [Tap(*self._cfg.point("more_button"), label="char_page_more"), Wait(2.0)] + icon

    def _on_farming(self, now: float, snap: Snapshot | None = None) -> list[Action]:
        # only on a real FARMING frame: never from the guide / auto-mode fallbacks that reuse this method
        read = self._maybe_read_class(now) if snap is not None and snap.state is State.FARMING else []
        if read:
            return read
        if not self._quest_mode:
            if (self._cfg.mode == "level" and snap is not None and not self._dungeon_window_active(now)
                    and not (self._last_promo is not None and now - self._last_promo < self._cfg.promo_settle_s)):
                return self._lf.on_farming(snap)
            return []
        if self._dungeon_window_active(now):
            return []  # inside / just after the dungeon: the quest panel is not reachable
        if self._last_promo is not None and now - self._last_promo < self._cfg.promo_settle_s:
            return []  # a promo window was just closed: let the screen settle first
        last = self._last_quest_tap
        if last is not None and now - last < self._cfg.quest_tap_interval_s:
            return []
        sb = snap.matches.get("strong_button_label") if snap is not None else None
        if (sb is not None and self._task_on("qi_upgrade") and self._strong_total < self._cfg.strong_total_max
                and (self._strong_last is None or now - self._strong_last >= self._cfg.strong_interval_s)):
            # D51: the "แข็งแกร่ง" button shows a red dot (detector checked) -> open its popup
            self._strong_last = now
            self._strong_total += 1
            return [Tap(sb.x, sb.y - 30, label="strong_button"), Wait(2.0)]
        if now < self._farm_until:
            return []  # D57: the game is hunting for the promotion condition: no quest taps meanwhile
        self._last_quest_tap = now
        chk = snap.matches.get("quest_done_check") if snap is not None else None
        if chk is None or not self._cfg.task_on("side_quests"):
            self._quest_check_taps = 0
        elif self._quest_check_taps < self._cfg.quest_check_max:
            # D50: a green check on a quest row = claimable; tap that row (x of the panel, y of the match)
            self._quest_check_taps += 1
            return [Tap(self._cfg.point("quest_panel")[0], chk.y, label="quest_check"), Wait(2.0)]
        for cat in CATEGORIES:
            cm = snap.matches.get(cat.template) if snap is not None else None
            if cm is None:
                self._cat_taps[cat.name] = 0
            elif not self._cfg.task_on(cat.task):
                self.category_skipped[cat.name] = self.category_skipped.get(cat.name, 0) + 1
            elif self._cat_taps.get(cat.name, 0) < self._cfg.quest_check_max:
                self._cat_taps[cat.name] = self._cat_taps.get(cat.name, 0) + 1
                return [Tap(self._cfg.point("quest_panel")[0], cm.y, label=f"quest_cat_{cat.name}"), Wait(2.0)]
        qx, qy = self._cfg.point("quest_panel")
        row = snap.quest_row_y if snap is not None else None
        # A1: tap the highlighted (tracked) row; a fixed point can land on another quest (stall row)
        return [Tap(qx, row if row is not None else qy, label="quest_panel"), Wait(2.0)]

    _BOUNTY_TAPS = 3    # "รับ"/"ไป" presses per visit of the board
    _BOUNTY_CANCELS = 3  # "ยกเลิก" presses in a row on the leave prompt

    def _on_bounty_page(self, snap: Snapshot) -> list[Action]:
        """D54: the "ประกาศจับ" board (side quest "นำ-ประกาศจับ"): quest mode accepts one bounty with
        the matched "รับ", then leaves with Back (the leave prompt is handled next)."""
        go = snap.matches.get("bounty_go_button")
        btn = snap.matches.get("bounty_accept_button")
        if self._quest_mode and self._bounty_taps < self._BOUNTY_TAPS:
            # an accepted bounty shows a green "ไป": press it (the user: accept, then go)
            if go is not None:
                self._bounty_taps += 1
                return [Tap(go.x, go.y, label="bounty_go"), Wait(3.0)]
            if btn is not None:
                self._bounty_taps += 1
                return [Tap(btn.x, btn.y, label="bounty_accept"), Wait(2.0)]
        return [Back(), Wait(1.5)]

    def _on_bounty_dialog(self, snap: Snapshot) -> list[Action]:
        btn = snap.matches.get("bounty_cancel_button")
        if btn is None or self._bounty_cancels >= self._BOUNTY_CANCELS:
            return [Capture("bounty_dialog_stuck"),
                    Halt("the bounty leave prompt stayed open: look at the capture")]
        self._bounty_cancels += 1
        return [Tap(btn.x, btn.y, label="bounty_cancel"), Wait(2.0)]

    def _on_strong_popup(self, snap: Snapshot) -> list[Action]:
        row = snap.matches.get("strong_upgrade_row")
        if (not self._task_on("qi_upgrade") or row is None
                or self._strong_popup_taps >= self._cfg.strong_popup_max):
            return [Back(), Wait(1.5)]
        self._strong_popup_taps += 1
        return [Tap(row.x, row.y, label="strong_upgrade_row"), Wait(2.5)]

    def _on_qi_page(self, snap: Snapshot, now: float) -> list[Action]:
        """D51: upgrade the red-dotted slots in rotation (select slot, press "อัปเกรด" once, next
        slot) until the button's red dot is gone (points 0/1). Taps come from this frame's dots."""
        btn = snap.matches.get("qi_upgrade_button")
        if not self._task_on("qi_upgrade") or btn is None or "qi_upgrade_dot" not in snap.matches:
            return [Back(), Wait(1.5)]
        if self._qi_visit >= self._cfg.qi_visit_max or self._qi_total >= self._cfg.qi_total_max:
            return [Capture("qi_page_stuck"), Back(), Wait(1.5)]
        slots = [snap.matches[k] for k in sorted((k for k in snap.matches if k.startswith("qi_slot_")),
                                                  key=lambda k: int(k[8:]))]
        if self._qi_phase == 0 and slots:
            m = slots[self._qi_idx % len(slots)]
            self._qi_phase = 1
            return [Tap(m.x - 44, m.y + 43, label="qi_slot"), Wait(1.2)]
        self._qi_phase = 0
        self._qi_idx += 1
        self._qi_visit += 1
        self._qi_total += 1
        return [Tap(btn.x, btn.y, label="qi_upgrade"), Wait(1.2)]

    def _on_quest_detail(self, snap: Snapshot) -> list[Action]:
        if not self._quest_mode:
            return [Tap(*self._cfg.point("quest_detail_close"), label="quest_detail_close"),
                    Wait(1.0)]
        m = snap.matches.get("quest_follow_button")
        x, y = (m.x, m.y) if m else self._cfg.point("quest_follow")
        return [Tap(x, y, label="quest_follow"), Wait(3.0)]

    def _on_boss_prompt(self, snap: Snapshot) -> list[Action]:
        if not self._cfg.task_on("boss_challenge"):
            return [Tap(*self._cfg.point("boss_cancel"), label="boss_cancel"), Wait(1.0)]
        # Known limitation: no "recommended DEF vs ours" check yet (needs digit reading);
        # the death-loop halt is the safety net.
        m = snap.matches.get("boss_challenge_row") or snap.matches.get("boss_challenge_row_dim")
        x, y = (m.x, m.y) if m else self._cfg.point("boss_accept")
        return [Tap(x, y, label="boss_accept"), Wait(3.0)]

    def _on_dead(self, now: float, new_death: bool) -> list[Action]:
        if new_death:  # the dialog stays up for several polls: count each death once
            self._deaths.append(now)
        self._prune_deaths(now)
        if len(self._deaths) > self._cfg.max_deaths_in_window:
            return [Capture("death_loop"),
                    Halt(f"death loop: {len(self._deaths)} deaths within "
                         f"{self._cfg.death_window_s:.0f}s (limit {self._cfg.max_deaths_in_window})")]
        mode = self._cfg.revive_mode
        return [Tap(*self._cfg.point(mode), label=mode), Wait(3.0)]

    def _on_map_open(self, now: float) -> list[Action]:
        if self._map_since is None:
            self._map_since = now
            return []
        if now - self._map_since >= self._cfg.map_open_max_s:
            self._map_since = now  # retry later if it somehow stays open
            return [Tap(*self._cfg.point("map_close"), label="map_close"), Wait(1.0)]
        return []

    _REP_BUTTONS = ("rep_ready_button", "rep_claim_button", "rep_promote_button")

    def _on_enhance_effect(self, snap: Snapshot) -> list[Action]:
        """The game's "เอฟเฟกต์ใหม่" popup: press its own "ยืนยัน" (capped, then Back)."""
        self._effect_taps += 1
        m = snap.matches.get("enh_effect_confirm")
        if m is None or self._effect_taps > 4:
            return [Back(), Wait(1.5)]
        return [Tap(m.x, m.y, label="enh_effect_confirm"), Wait(1.5)]

    def _rep_goto_rows(self):
        """(row template, task switch, tap label, cooldown s): the game's own "ไป" does the work."""
        return (("rep_goto_gem_row", "socket_gem", "rep_goto_gem", 0.0),
                ("rep_goto_enhance_row", "enhance", "rep_goto_enhance", 0.0),  # "ตีบวกอุปกรณ์ N ครั้ง": the game leads to the enhance page
                ("rep_goto_arena_row", "arena", "rep_goto_arena", 0.0),  # the arena page does the battles (_on_arena)
                ("rep_goto_farm_row", "level_farm", "rep_goto_farm", self._cfg.rep_farm_cooldown_s),
                ("rep_goto_farm_row2", "level_farm", "rep_goto_farm", self._cfg.rep_farm_cooldown_s))

    def _on_reputation(self, snap: Snapshot, now: float) -> list[Action]:
        """"ชื่อเสียง" page (user's description, 2026-12-04): only the buttons the game offers in
        this very frame are pressed, in the order ready ("เสร็จสิ้น", orange with a red dot; the
        green "เสร็จสิ้นแล้ว" is not matched) -> claim ("รับ") -> promote ("เลื่อนขั้น"). The
        condition rows are never tapped. Each button is capped per visit and in total."""
        if not self._quest_mode or not self._cfg.task_on("reputation"):
            return [Back(), Wait(1.5)]
        cfg = self._cfg
        goto = snap.matches.get("rep_goto_button")
        blocked = False
        card = snap.matches.get("rep_card_enhance_button")
        if card is not None and cfg.task_on("enhance"):
            # the game's equipment card hides a condition row: its own "ตีบวกเดี๋ยวนี้" leads to the enhance page
            if self._rep_total >= cfg.reputation_total_max:
                return [Capture("reputation_card_loop"),
                        Halt(f"the equipment card's enhance button did not clear the promotion condition after "
                             f"{cfg.reputation_total_max} presses: look at the capture")]
            self._rep_total += 1
            self._rep_last_promote = False
            return [Tap(card.x, card.y, label="rep_card_enhance"), Wait(2.5)]
        if goto is not None:
            # D57: a promotion condition is still open ("ไป"). Only a known category row is followed;
            # promote is NOT pressed meanwhile (the game would just refuse, and the cap would halt us).
            blocked = True
            for row_name, task, label, cooldown in self._rep_goto_rows():
                row = snap.matches.get(row_name)
                if row is None or abs(goto.y - row.y) >= 35 or not cfg.task_on(task):
                    continue
                if task == "arena" and self._arena_probes >= cfg.arena_challenge_max:
                    continue  # as many entries as battles needed: never more this run
                last = self._rep_goto_last.get("farm" if label == "rep_goto_farm" else row_name)
                if cooldown and last is not None and now - last < cooldown:
                    break  # the game is already working on it (hunting): leave the page
                if self._rep_goto_taps >= cfg.reputation_taps_per_visit:
                    break
                if self._rep_total >= cfg.reputation_total_max:
                    return [Capture("reputation_goto_loop"),
                            Halt(f"the promotion condition '{task}' did not complete after "
                                 f"{cfg.reputation_total_max} presses: look at the capture")]
                self._rep_goto_taps += 1
                self._rep_total += 1
                self._rep_last_promote = False
                if task == "arena":
                    self._arena_probes += 1
                self._rep_goto_last["farm" if label == "rep_goto_farm" else row_name] = now
                if cooldown:
                    self._farm_until = now + cooldown
                return [Tap(goto.x, goto.y, label=label), Wait(2.5)]
        for name in self._REP_BUTTONS:
            if blocked and name == "rep_promote_button":
                continue
            m = snap.matches.get(name)
            if m is None or self._rep_taps.get(name, 0) >= cfg.reputation_taps_per_visit:
                continue
            if self._rep_total >= cfg.reputation_total_max:
                return [Capture("reputation_stuck"),
                        Halt("the reputation page keeps coming back after "
                             f"{cfg.reputation_total_max} presses: look at the capture")]
            self._rep_taps[name] = self._rep_taps.get(name, 0) + 1
            self._rep_total += 1
            self._rep_last_promote = name == "rep_promote_button"
            return [Tap(m.x, m.y, label=name), Wait(2.0)]
        return [Back(), Wait(1.5)]

    def _on_arena(self, snap: Snapshot) -> list[Action]:
        """"ศึกจอมยุทธ์" page: press the matched "ท้าทาย" of the last (lowest score) opponent, at most
        arena_challenge_max times a run, with a picture of what comes next; otherwise leave. The battle
        screens after a press are unexplored: they are handled as unknown screens (captured)."""
        cfg = self._cfg
        btn = snap.matches.get("arena_challenge_button")
        if (not self._quest_mode or not cfg.task_on("arena") or btn is None
                or self._arena_challenges >= cfg.arena_challenge_max):
            return [Back(), Wait(1.5)]
        self._arena_challenges += 1
        return [Tap(btn.x, btn.y, label="arena_challenge"), Wait(4.0), Capture("arena_after_challenge")]

    def _on_arena_result(self, snap: Snapshot) -> list[Action]:
        """Battle result screen: its own green "ออก" (matched) leaves it; "ลองอีกครั้ง" is never pressed. Capped per visit."""
        if not self._quest_mode:
            return []
        btn = snap.matches.get("arena_exit_button")
        if btn is None:
            return [Back(), Wait(1.5)]
        if self._arena_result_taps >= 3:
            return [Capture("arena_result_stuck"),
                    Halt("the battle result screen stays after 3 presses of its exit button: look at the capture")]
        self._arena_result_taps += 1
        return [Tap(btn.x, btn.y, label="arena_exit"), Wait(2.5)]

    def _on_mount_choice(self, snap: Snapshot) -> list[Action]:
        """Free 30-min trial mount. The "choose" button alone did nothing on the box phones (477 s
        stuck), so an animal is tapped first (the left one: the mount is a free trial either
        way), then the game's own button; capped so a screen that never leaves ends in a halt."""
        if self._mount_cycles >= self._cfg.mount_choice_max:
            return [Capture("mount_stuck"),
                    Halt("the mount choice screen stayed after the animal + choose taps: "
                         "look at the capture")]
        animal = snap.matches.get("mount_animal_rooster")
        if self._mount_step == 0 and animal is not None:
            self._mount_step = 1
            # the animal stands ~240 px above its name plate; derived from the matched label
            return [Tap(animal.x, animal.y - MOUNT_ANIMAL_DY, label="mount_animal"), Wait(1.5)]
        self._mount_step = 0
        self._mount_cycles += 1
        m = snap.matches.get("mount_choice_button")
        x, y = (m.x, m.y) if m else self._cfg.point("mount_choice")
        return [Tap(x, y, label="mount_choice"), Wait(3.0)]

    def _on_unknown(self, now: float) -> list[Action]:
        recent_promo = (self._last_promo is not None
                        and now - self._last_promo < self._cfg.promo_unknown_grace_s)
        if recent_promo or self._dungeon_window_active(now):
            # Promo chain: the screen between two windows is not an "unknown screen" yet.
            # In the dungeon a Back could open a leave-dungeon dialog.
            # A Back here could open a leave-dungeon dialog: keep a picture, press nothing.
            last = self._last_unknown_capture
            if last is None or now - last >= UNKNOWN_CAPTURE_COOLDOWN_S:
                self._last_unknown_capture = now
                return [Capture("unknown")]
            return []
        if self._unknown_since is None:
            self._unknown_since = now
            self._backed_out = False
            self._unknown_cinematic = (self._cinematic_seen is not None
                                       and now - self._cinematic_seen <= 20.0)
            last = self._last_unknown_capture
            if last is None or now - last >= UNKNOWN_CAPTURE_COOLDOWN_S:
                self._last_unknown_capture = now
                return [Capture("unknown")]  # keep a picture of the unfamiliar screen
            return []  # rate-limited so a 4 h run cannot flood the disk
        elapsed = now - self._unknown_since
        if self._cfg.on_unknown == "halt":
            # Something new: stop, keep a picture and let a human look. Pressing Back at random
            # can open the quit dialog or leave the quest half-done.
            limit = (max(self._cfg.unknown_halt_s, self._cfg.cutscene_unknown_halt_s)
                     if self._unknown_cinematic else self._cfg.unknown_halt_s)
            if elapsed >= limit:
                return [Capture("unknown_halt"),
                        Halt("an unrecognised screen stayed open: look at captures/ and add it")]
            return []
        if elapsed >= self._cfg.unknown_restart_s:
            self._unknown_since = None  # next unknown screen is a new episode
            self._backed_out = False
            return [Capture("unknown_restart"), *self._restart(now)]
        if elapsed >= self._cfg.unknown_back_s and not self._backed_out:
            self._backed_out = True
            return [Back(), Wait(2.0)]
        return []

    def _on_loading(self, now: float) -> list[Action]:
        """A flat-colour screen is normal for a few seconds; restart only if it never ends."""
        if self._loading_since is None:
            self._loading_since = now
            return []
        if now - self._loading_since >= self._cfg.unknown_restart_s:
            self._loading_since = None
            return [Capture("loading_stuck"), *self._restart(now)]
        return []

    def _dc_capture_once(self, reason: str) -> list[Action]:
        if reason in self._dc_captured:
            return []
        self._dc_captured.add(reason)
        return [Capture(reason)]

    def _on_disconnected(self, snap: Snapshot, now: float) -> list[Action]:
        """D30: the "หลุดจากการเชื่อมต่อ" dialog. The ONLY tap is the "ยืนยัน" position matched in
        this very frame: never a remembered point, never "กลับไปที่ล็อกอิน", never the stacked
        quick-use popup's "ใช้". The -406 strip means maintenance: wait and re-confirm every
        disconnect_maint_retry_s, never restart; a dialog that will not go away is cut by the
        confirm cap + restart (normal D23 back-off) or, in maintenance, by recovery_give_up_s."""
        cfg = self._cfg
        if self._failing_since is None:
            self._failing_since = now
        out = self._dc_capture_once("disconnected")
        if "disconnect_maint_406" in snap.matches:
            self._dc_maint = True
            out += self._dc_capture_once("maintenance_406")
        button = snap.matches.get("disconnect_confirm")
        if button is not None:
            self._dc_no_button_since = None

        if self._dc_maint:
            # The strip fades a few seconds after each tap (disconnected_wait1): once seen, the
            # whole episode counts as maintenance, so a faded strip never leads to a restart.
            if now - self._failing_since >= cfg.recovery_give_up_s:
                return out + [Capture("recovery_gave_up"),
                              Halt(f"the server stayed in maintenance (-406) for "
                                   f"{now - self._failing_since:.0f}s: check by hand")]
            last = self._dc_last_tap
            if button is None or (last is not None and now - last < cfg.disconnect_maint_retry_s):
                return out
            return out + self._dc_confirm(button, now)

        last = self._dc_last_tap
        if last is not None and now - last < cfg.disconnect_retap_s:
            # D32: poll again soon (the -406 strip is visible ~10 s after the tap) but do not tap
            # again before disconnect_retap_s; seeing the strip once switches to maintenance
            return out
        if button is None:
            if self._dc_no_button_since is None:
                self._dc_no_button_since = now
            if now - self._dc_no_button_since >= cfg.disconnect_no_button_s:
                self._dc_no_button_since = None
                self._dc_taps = 0
                self._dc_last_tap = None
                return out + self._restart(now)
            return out
        if self._dc_taps >= cfg.disconnect_max_confirms:
            self._dc_taps = 0
            self._dc_last_tap = None
            return out + self._restart(now)
        return out + self._dc_confirm(button, now)

    def _dc_confirm(self, button, now: float) -> list[Action]:
        self._dc_taps += 1
        self._dc_last_tap = now
        return [Tap(button.x, button.y, label="disconnect_confirm"),
                Wait(self._cfg.disconnect_confirm_wait_s)]

    def _on_load_failed(self, now: float) -> list[Action]:
        """Tap "retry" (never "exit"); after too many dialogs in a row restart the game."""
        self._loadfail_taps += 1
        if self._loadfail_taps >= self._cfg.load_fail_max_retries:
            self._loadfail_taps = 0
            return [Capture("load_fail"), *self._restart(now)]
        return [Tap(*self._cfg.point("load_retry"), label="load_retry"),
                Wait(self._cfg.load_fail_retry_wait_s)]

    def _restart(self, now: float) -> list[Action]:
        """Restart the game; the first few are immediate, later ones back off, and a failure
        streak that lasts too long stops the bot instead of hammering the game forever."""
        self._restarts += 1
        if self._failing_since is None:
            self._failing_since = now
        cfg = self._cfg
        if now - self._failing_since >= cfg.recovery_give_up_s:
            return [Capture("recovery_gave_up"),
                    Halt(f"the game did not recover for {now - self._failing_since:.0f}s "
                         f"({self._restarts} restarts): check the emulator/network by hand")]
        if self._restarts <= cfg.restart_free_count:
            return [StopApp(), Wait(2.0), StartApp(), Wait(GAME_LAUNCH_WAIT_S)]
        k = self._restarts - cfg.restart_free_count
        delay = min(cfg.restart_backoff_base_s * 2 ** (k - 1), cfg.restart_backoff_max_s)
        return [StopApp(), Wait(delay), StartApp(), Wait(GAME_LAUNCH_WAIT_S)]

    def _prune_deaths(self, now: float) -> None:
        cutoff = now - self._cfg.death_window_s
        self._deaths = [t for t in self._deaths if t > cutoff]
