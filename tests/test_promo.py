"""Promo / event windows (D29): big shop/event windows, reward dialogs and the cloud-bot offer.

The bot may tap ONLY the matched close-X template position inside such a window: never a
remembered point, never a button/row ('ไป', 'ไปเปิดบอส', 'รับ', 'เปิด US$..', 'ซื้อ'). No X matched
= no tap. Real-frame tests skip when tests/frames is absent."""
import itertools
import random
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.states.detector import PRIORITY, Detector
from bot.states.policy import Policy
from bot.states.types import (Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Tap,
                              Wait)
from bot.vision.templates import TEMPLATE_SPECS, Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"
PKG = "com.efun.aerxjhw.sea.ld"

have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")

DIALOG, BIG, CLOUD = "promo_close_dialog", "promo_close_big", "promo_close_cloud"
PRICE, BUY = "promo_price_usd", "promo_buy_button"
X_NAMES = (DIALOG, BIG, CLOUD)
MONEY = (PRICE, BUY)
PROMO_TEMPLATES = (*X_NAMES, *MONEY)

# frame -> (chosen X template, expected centre)
PROMO_FRAMES = {
    "promo_champion1": (BIG, (1495, 115)),
    "promo_reward_done1": (DIALOG, (1130, 250)),
    "promo_cloudbot1": (CLOUD, (1275, 195)),
    "promo_unknown_1334": (DIALOG, (1470, 120)),
    "promo_unknown_1337": (DIALOG, (1130, 250)),
}
# template -> frames where it must be found. The dialog X is the generic close button of every
# round-gold dialog (it also scores >= 0.9 on the announcement, quick-use, quit and quest windows),
# so for it the test is: no frame that is otherwise unclaimed (UNKNOWN/FARMING/LOADING) hits.
HITS = {
    DIALOG: {"promo_reward_done1", "promo_unknown_1334", "promo_unknown_1337"},
    BIG: {"promo_champion1", "promo_reward_done1", "promo_unknown_1337"},
    CLOUD: {"promo_cloudbot1"},
    PRICE: {"promo_cloudbot1"},
    BUY: {"promo_unknown_1337"},
}
# states that must stay exactly as they were (the new state must not eat them); the last four
# carry the same gold dialog X (r2/announce2/s3/quit1/q0 score >= 0.9 on it)
UNCHANGED = {
    "menu1": State.EQUIP_OFFER, "boss_page1": State.BOSS_PAGE,
    "dungeon_page1": State.DUNGEON_PAGE, "indungeon1": State.IN_DUNGEON,
    "indungeon2": State.IN_DUNGEON, "indungeon3": State.IN_DUNGEON,
    "indungeon4": State.IN_DUNGEON, "boss_fight1": State.IN_BOSS_FIGHT,
    "quicklevel1": State.EVENT_POPUP, "event1": State.EVENT_POPUP,
    "promo_ad1": State.EVENT_POPUP, "quit1": State.QUIT_CONFIRM, "jigsaw1": State.JIGSAW,
    "r2": State.ANNOUNCEMENT, "announce2": State.ANNOUNCEMENT, "s3": State.POPUP_QUICKUSE,
    "q0": State.QUEST_DETAIL, "d1": State.POPUP_QUICKUSE,
}
UNCLAIMED = (State.UNKNOWN, State.FARMING, State.LOADING)
# English-UI Settings dialog + "language change" Notice dialog (generic gold X, so PROMO_WINDOW): no promo state is
# intended for it; it gets its own state when the language-switch step is built
NOT_PROMO_TRUTH = {"en_lang_confirm1", "en_more_menu1", "en_settings_lang1"}


@pytest.fixture(scope="module")
def library():
    return TemplateLibrary(TEMPLATES)


@pytest.fixture(scope="module")
def frames():
    out = {}
    for p in FRAMES.glob("*.png"):
        if p.stem in NOT_PROMO_TRUTH:
            continue
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            out[p.stem] = img
    return out


@pytest.fixture(scope="module")
def unclaimed(library, frames):
    """Frames no known screen claims (state without any promo entry is UNKNOWN/FARMING/LOADING)."""
    import bot.states.detector as det_mod
    saved = det_mod.PRIORITY
    det_mod.PRIORITY = [(n, s) for n, s in saved if s is not State.PROMO_WINDOW]
    try:
        return {f for f, img in frames.items()
                if Detector(library, PKG).detect(img, PKG).state in UNCLAIMED}
    finally:
        det_mod.PRIORITY = saved


@pytest.fixture(scope="module")
def scores(library, frames):
    """template -> {frame: best score anywhere in its ROI} (threshold off)."""
    return {n: {f: (lambda m: m.score if m else -1.0)(library.find(img, n, threshold=-1.0))
                for f, img in frames.items()} for n in PROMO_TEMPLATES}


def fresh(library):
    return Detector(library, PKG)


# ---- templates on real frames ------------------------------------------------------------------

def test_state_and_templates_exist():
    assert State.PROMO_WINDOW
    for name in PROMO_TEMPLATES:
        assert name in TEMPLATE_SPECS, name
        assert (TEMPLATES / f"{name}.png").is_file(), name


def test_spec_shapes_follow_the_design():
    assert TEMPLATE_SPECS[BIG].roi == (1420, 50, 1580, 190) and TEMPLATE_SPECS[BIG].pre == "none"
    assert TEMPLATE_SPECS[DIALOG].roi == (1050, 60, 1560, 320)
    assert TEMPLATE_SPECS[DIALOG].pre == "none"
    assert TEMPLATE_SPECS[CLOUD].roi == (1190, 120, 1360, 270)
    assert TEMPLATE_SPECS[CLOUD].pre == "white"
    assert TEMPLATE_SPECS[PRICE].roi == (600, 700, 1200, 860)


@have_frames
@pytest.mark.parametrize("name", [BIG, CLOUD, PRICE, BUY])
def test_template_found_only_in_its_own_frames(library, frames, name):
    for frame, img in frames.items():
        m = library.find(img, name)
        if frame in HITS[name]:
            assert m is not None, f"{name} missing in {frame}"
        else:
            assert m is None, f"{name} false positive in {frame}: {m.score:.3f}"


@have_frames
def test_dialog_x_is_found_in_its_frames_and_only_on_claimed_screens_elsewhere(
        library, frames, unclaimed):
    for frame, img in frames.items():
        m = library.find(img, DIALOG)
        if frame in HITS[DIALOG]:
            assert m is not None, f"{DIALOG} missing in {frame}"
        elif m is not None:  # same art on other dialogs: they must be claimed by their own state
            assert frame not in unclaimed, f"{DIALOG} on an unclaimed frame {frame}: {m.score:.3f}"


@have_frames
@pytest.mark.parametrize("name", PROMO_TEMPLATES)
def test_template_score_gap_is_wide(scores, unclaimed, name):
    hit = min(scores[name][f] for f in HITS[name])
    others = {f: s for f, s in scores[name].items() if f not in HITS[name]}
    if name == DIALOG:  # generic art: judged against the frames nothing else claims
        others = {f: s for f, s in others.items() if f in unclaimed}
    other = max(others.values())
    assert hit - other >= 0.2, (name, hit, other)
    thr = TEMPLATE_SPECS[name].threshold
    assert other < thr <= hit, (name, other, thr, hit)
    assert hit >= 0.9 and other <= 0.7, (name, hit, other)


@have_frames
@pytest.mark.parametrize("frame", sorted(PROMO_FRAMES))
def test_promo_frame_is_promo_window_with_the_expected_x(library, frames, frame):
    s = fresh(library).detect(frames[frame], PKG)
    assert s.state is State.PROMO_WINDOW, (frame, s.state)
    name, (ex, ey) = PROMO_FRAMES[frame]
    chosen = next(s.matches[n] for n in X_NAMES if n in s.matches)
    assert s.matches[name] is chosen
    assert abs(chosen.x - ex) <= 15 and abs(chosen.y - ey) <= 15, (frame, chosen)


@have_frames
def test_dialog_x_is_preferred_over_the_big_x_when_both_are_in_the_frame(library, frames):
    for frame in ("promo_reward_done1", "promo_unknown_1337"):
        s = fresh(library).detect(frames[frame], PKG)
        assert DIALOG in s.matches and BIG in s.matches, frame
        p = make("quest")[0]
        a = p.decide(s)
        d = s.matches[DIALOG]
        assert taps(a) == [(d.x, d.y)], frame


@have_frames
def test_money_cues_are_collected_in_a_promo_window(library, frames):
    s = fresh(library).detect(frames["promo_cloudbot1"], PKG)
    assert PRICE in s.matches and CLOUD in s.matches
    s = fresh(library).detect(frames["promo_unknown_1337"], PKG)
    assert BUY in s.matches
    s = fresh(library).detect(frames["promo_champion1"], PKG)
    assert PRICE not in s.matches and BUY not in s.matches


@have_frames
def test_other_screens_keep_their_state(library, frames):
    for name, img in frames.items():
        st = fresh(library).detect(img, PKG).state
        if name in PROMO_FRAMES:
            assert st is State.PROMO_WINDOW, name
        else:
            assert st is not State.PROMO_WINDOW, name
    for name, state in UNCHANGED.items():
        if name in frames:
            assert fresh(library).detect(frames[name], PKG).state is state, name


# ---- detector priority (fake library) ----------------------------------------------------------

class FakeLibrary:
    def __init__(self, present=()):
        self.present = set(present)

    def find(self, frame, name, threshold=None):
        return Match(100, 100, 0.99) if name in self.present else None


BLANK = np.full((900, 1600, 3), (30, 40, 30), np.uint8)


def detect(present, guide=False):
    det = Detector(FakeLibrary(present), PKG,
                   guide_finder=(lambda f: Match(5, 5, 1.0)) if guide else (lambda f: None),
                   exp_reader=lambda f, lib: None)
    return det.detect(BLANK, PKG)


LOWER = {"auto_mode_title", "announcement_title", "login_icons", "char_select_header",
         "loading_gate_art", "dungeon_page_title", "boss_page_def_label", "quest_follow_button",
         "boss_challenge_row", "boss_challenge_row_dim", "event_popup_close", "quick_use_title",
         "map_globe", "cutscene_skip", "tap_to_continue_text", "guide_boss_text", "hud_caret",
         "menu_back_arrow"}
UPPER = [("revive_title", State.DEAD), ("faction_choice", State.CHOICE_REQUIRED),
         ("quit_confirm_text", State.QUIT_CONFIRM), ("load_fail_text", State.LOAD_FAILED),
         ("equip_offer_button", State.EQUIP_OFFER), ("chapter_title_label", State.CHAPTER_TITLE),
         ("skin_reward_title", State.SKIN_REWARD), ("mount_choice_button", State.MOUNT_CHOICE),
         ("jigsaw_instruction", State.JIGSAW),
         ("dungeon_result_title", State.DUNGEON_RESULT),
         ("dungeon_timer_label", State.IN_DUNGEON), ("boss_result_title", State.BOSS_RESULT),
         ("boss_fight_title", State.IN_BOSS_FIGHT)]


@pytest.mark.parametrize("x", [BIG, CLOUD])
def test_unique_art_x_outranks_the_lower_screens(x):
    assert detect({x, *LOWER}, guide=True).state is State.PROMO_WINDOW


def test_generic_dialog_x_yields_to_every_other_screen_but_beats_the_hud():
    for lower in LOWER - {"hud_caret"}:
        assert detect({DIALOG, lower}).state is not State.PROMO_WINDOW, lower
    assert detect({DIALOG, "hud_caret"}).state is State.PROMO_WINDOW
    assert detect({DIALOG}, guide=True).state is State.GUIDE_HINT
    assert detect({DIALOG}).state is State.PROMO_WINDOW


@pytest.mark.parametrize("x", X_NAMES)
@pytest.mark.parametrize("top,state", UPPER)
def test_promo_x_sits_below_dead_choice_dialogs_and_dungeon_boss_states(x, top, state):
    assert detect({x, top}).state is state


def test_promo_entries_in_the_priority_list():
    names = [n for n, _ in PRIORITY]
    i = names.index("boss_fight_title")
    # D32: the offline-reward label sits right after boss_fight_title, then the promo X cues
    assert names[i + 1] == "offline_reward_label"
    assert names[i + 2:i + 4] == [BIG, CLOUD]
    assert names[-1] == DIALOG
    assert all(s is State.PROMO_WINDOW for n, s in PRIORITY if n in X_NAMES)
    assert PRICE not in names and BUY not in names  # money cues never decide a state


@pytest.mark.parametrize("money", [PRICE, BUY, "both"])
def test_a_money_cue_alone_never_decides_the_state(money):
    present = set(MONEY) if money == "both" else {money}
    assert detect(present).state is not State.PROMO_WINDOW
    assert detect({*present, "event_popup_close"}).state is State.EVENT_POPUP
    assert detect({*present, "menu_back_arrow"}).state is State.MENU_SCREEN


def test_promo_window_collects_every_x_and_money_match():
    s = detect({DIALOG, BIG, CLOUD, PRICE, BUY})
    assert s.state is State.PROMO_WINDOW
    assert set(s.matches) == {DIALOG, BIG, CLOUD, PRICE, BUY}
    s = detect({CLOUD})
    assert set(s.matches) == {CLOUD}
    assert set(detect({BIG, BUY}).matches) == {BIG, BUY}


# ---- policy helpers ----------------------------------------------------------------------------

class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(mode="quest", **kw):
    extra = {"farm_monster": "x"} if mode == "monster" else {}
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, **extra, **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def halted(actions):
    return any(isinstance(a, Halt) for a in actions)


def captured(actions, reason):
    return any(isinstance(a, Capture) and a.reason == reason for a in actions)


def backs(actions):
    return sum(isinstance(a, Back) for a in actions)


def promo(*xs, money=(), extra=()):
    """PROMO_WINDOW snapshot. xs = (template, x, y)."""
    m = {n: Match(x, y, 0.99) for n, x, y in xs}
    m.update({n: Match(800, 700, 0.99) for n in money})
    m.update({n: Match(700, 400, 0.99) for n in extra})
    return Snapshot(State.PROMO_WINDOW, matches=m)


# ---- policy: the only tap is the matched X -----------------------------------------------------

@pytest.mark.parametrize("mode", ["quest", "level", "monster"])
def test_taps_the_matched_x_in_every_mode(mode):
    p, cfg, _ = make(mode)
    a = p.decide(promo((BIG, 1495, 115)))
    assert taps(a) == [(1495, 115)]
    assert [t.label for t in a if isinstance(t, Tap)] == ["promo_close"]
    assert [w.seconds for w in a if isinstance(w, Wait)] == [cfg.promo_close_wait_s]
    assert not any(isinstance(t, (Back, StopApp, StartApp, Halt)) for t in a)


def test_choice_order_is_dialog_then_big_then_cloud():
    f = lambda: make()[0]
    assert taps(f().decide(promo((BIG, 1, 2), (DIALOG, 3, 4), (CLOUD, 5, 6)))) == [(3, 4)]
    assert taps(f().decide(promo((BIG, 1, 2), (CLOUD, 5, 6)))) == [(1, 2)]
    assert taps(f().decide(promo((CLOUD, 5, 6)))) == [(5, 6)]


def test_never_taps_a_row_button_even_when_those_are_matched():
    extras = ("event_go_button", "go", "claim", "open", "buy", "ไป", "รับ", "เปิด", "ซื้อ",
              "boss_challenge_row", "quest_follow_button", "event_popup_close",
              "equip_offer_close", "menu_back_arrow", "skin_reward_button")
    p, _, _ = make()
    a = p.decide(promo((DIALOG, 1130, 250), money=MONEY, extra=extras))
    assert taps(a) == [(1130, 250)]


@pytest.mark.parametrize("mode", ["quest", "level", "monster"])
def test_no_x_never_taps_anything(mode):
    p, _, clock = make(mode)
    for t in range(6):
        clock.t = t * 2
        a = p.decide(promo(money=MONEY, extra=("event_go_button", "ไป", "รับ", "ซื้อ")))
        assert not taps(a)


def test_safety_property_every_tap_is_the_chosen_x_position():
    rng = random.Random(29)
    pool = [DIALOG, BIG, CLOUD, PRICE, BUY, "event_go_button", "ไป", "รับ", "เปิด", "ซื้อ",
            "boss_challenge_row", "quest_follow_button", "event_popup_close", "hud_caret",
            "equip_offer_close", "menu_back_arrow", "skin_reward_button", "guide_boss_text"]
    for trial in range(400):
        mode = rng.choice(["quest", "level", "monster"])
        p, cfg, clock = make(mode, promo_chain_max=rng.choice([1, 2, 5, 12]),
                             promo_same_close_max=rng.choice([1, 2, 3]),
                             promo_back_max=rng.choice([0, 1, 2]))
        clock.t = rng.uniform(0, 1000)
        for step in range(rng.randint(1, 8)):
            clock.t += rng.uniform(0, 5)
            names = rng.sample(pool, rng.randint(0, len(pool)))
            matches = {n: Match(rng.randint(0, 1600), rng.randint(0, 900), rng.random())
                       for n in names}
            snap = Snapshot(State.PROMO_WINDOW, matches=matches)
            chosen = next((matches[n] for n in X_NAMES if n in matches), None)
            for a in p.decide(snap):
                if isinstance(a, Tap):
                    assert chosen is not None, (trial, step, names)
                    assert (a.x, a.y) == (chosen.x, chosen.y), (trial, step, names)
                    assert a.label == "promo_close"


def test_money_cue_alone_never_taps_and_captures_once():
    p, _, clock = make()
    clock.t = 0
    a = p.decide(promo(money=(PRICE,)))
    assert not taps(a) and captured(a, "promo_purchase")
    clock.t = 2
    a = p.decide(promo(money=(PRICE,)))
    assert not taps(a) and not captured(a, "promo_purchase")


def test_cloud_bot_money_cue_is_captured_once_per_episode_and_x_is_still_tapped():
    p, _, clock = make()
    snap = promo((CLOUD, 1275, 195), money=(PRICE,))
    clock.t = 0
    a = p.decide(snap)
    assert captured(a, "promo_purchase") and taps(a) == [(1275, 195)]
    clock.t = 2  # the window did not go away: same episode, no second capture
    a = p.decide(snap)
    assert not captured(a, "promo_purchase") and taps(a) == [(1275, 195)]
    # the window closed and a new one opens: a new episode
    clock.t = 5
    p.decide(Snapshot(State.FARMING))
    clock.t = 6
    assert captured(p.decide(snap), "promo_purchase")


def test_buy_button_cue_also_captures():
    p, _, _ = make()
    a = p.decide(promo((DIALOG, 1130, 250), money=(BUY,)))
    assert captured(a, "promo_purchase") and taps(a) == [(1130, 250)]


def test_no_capture_without_a_money_cue():
    a = make()[0].decide(promo((BIG, 1495, 115)))
    assert not any(isinstance(x, Capture) for x in a)


# ---- policy: no X ------------------------------------------------------------------------------

def test_no_x_presses_back_n_times_then_captures_and_halts():
    p, cfg, clock = make(promo_back_max=2)
    out = []
    for t in (0, 2, 4, 6):
        clock.t = t
        out.append(p.decide(promo()))
    assert [backs(a) for a in out] == [1, 1, 0, 0]
    assert not halted(out[0]) and not halted(out[1])
    assert halted(out[2]) and captured(out[2], "promo_no_close")
    assert not any(taps(a) for a in out)


def test_back_max_zero_halts_at_once():
    p, _, _ = make(promo_back_max=0)
    a = p.decide(promo())
    assert halted(a) and captured(a, "promo_no_close") and not backs(a) and not taps(a)


def test_no_x_back_counter_restarts_for_a_new_episode():
    p, _, clock = make(promo_back_max=1)
    assert backs(p.decide(promo())) == 1
    clock.t = 5
    p.decide(Snapshot(State.FARMING))
    clock.t = 10
    assert backs(p.decide(promo())) == 1


# ---- policy: guards ----------------------------------------------------------------------------

def test_chain_guard_halts_after_too_many_closes_in_the_window():
    p, _, clock = make(promo_chain_max=4, promo_chain_window_s=180.0, promo_same_close_max=99)
    for i in range(4):
        clock.t = i * 10
        a = p.decide(promo((BIG, 1495 + i * 30, 115)))  # distinct places: not the same-X guard
        assert taps(a) and not halted(a)
        p.decide(Snapshot(State.FARMING))
    clock.t = 45
    a = p.decide(promo((BIG, 1495, 115)))
    assert halted(a) and not taps(a) and any(isinstance(x, Capture) for x in a)


def test_chain_closes_age_out_of_the_window():
    p, _, clock = make(promo_chain_max=2, promo_chain_window_s=60.0, promo_same_close_max=99)
    for t in (0, 100, 200, 300):
        clock.t = t
        a = p.decide(promo((BIG, 1495, 115)))
        assert taps(a) and not halted(a)


def test_same_x_repeat_guard_halts_on_the_next_tap():
    p, _, clock = make(promo_same_close_max=3, promo_chain_max=99)
    for i in range(3):
        clock.t = i * 3
        a = p.decide(promo((DIALOG, 1130 + i, 250)))  # within +-10 px = the same X
        assert taps(a) and not halted(a)
    clock.t = 9
    a = p.decide(promo((DIALOG, 1135, 252)))
    assert halted(a) and not taps(a) and any(isinstance(x, Capture) for x in a)


def test_same_x_guard_is_per_template_and_position():
    p, _, clock = make(promo_same_close_max=2, promo_chain_max=99)
    seq = [(DIALOG, 1130, 250), (DIALOG, 1130, 250), (BIG, 1495, 115), (BIG, 1495, 115),
           (DIALOG, 1130, 250), (DIALOG, 1470, 120), (DIALOG, 1470, 120)]
    for i, x in enumerate(seq):
        clock.t = i * 3
        a = p.decide(promo(x))
        assert taps(a) and not halted(a), i


def test_same_x_guard_forgets_old_taps_after_the_window():
    p, _, clock = make(promo_same_close_max=2, promo_chain_max=99, promo_chain_window_s=60.0)
    for t in (0, 100, 200, 300, 400):  # one ad every ~100 s at the same place: normal
        clock.t = t
        a = p.decide(promo((BIG, 1495, 115)))
        assert taps(a) and not halted(a)


def test_no_tap_inside_the_dungeon_window_only_one_capture():
    p, _, clock = make(mode="quest")
    clock.t = 0
    p.decide(Snapshot(State.IN_DUNGEON))  # opens the dungeon window
    assert p._dungeon_window_active(clock.t)
    clock.t = 2
    a = p.decide(promo((CLOUD, 1275, 195), money=(PRICE,)))
    assert not taps(a) and not backs(a) and not halted(a)
    assert sum(isinstance(x, Capture) for x in a) == 1
    clock.t = 4
    a = p.decide(promo((CLOUD, 1275, 195)))
    assert not a  # still the same episode: no second capture, no tap


def test_no_tap_inside_the_boss_window():
    p, cfg, clock = make(mode="quest")
    p.decide(Snapshot(State.IN_BOSS_FIGHT))
    clock.t = 3
    a = p.decide(promo((BIG, 1495, 115)))
    assert not taps(a) and not backs(a)


# ---- policy: neighbours (unknown grace, quest-panel settle) ------------------------------------

def unknown():
    return Snapshot(State.UNKNOWN)


def test_unknown_right_after_a_promo_does_not_start_the_halt_timer():
    p, _, clock = make(on_unknown="halt", unknown_halt_s=8.0, promo_unknown_grace_s=10.0)
    clock.t = 100
    p.decide(promo((BIG, 1495, 115)))
    for t in (101, 104, 107, 109):  # in a chain of promos: UNKNOWN between windows
        clock.t = t
        a = p.decide(unknown())
        assert not halted(a) and not taps(a) and not backs(a)
    # the grace ends at 110; the halt timer starts only then
    clock.t = 111
    a = p.decide(unknown())
    assert not halted(a)
    clock.t = 120
    assert halted(p.decide(unknown()))


def test_unknown_in_the_grace_is_captured_but_rate_limited():
    p, _, clock = make(on_unknown="halt", promo_unknown_grace_s=10.0)
    clock.t = 0
    p.decide(promo((BIG, 1495, 115)))
    clock.t = 1
    assert captured(p.decide(unknown()), "unknown")
    clock.t = 2
    assert not p.decide(unknown())  # cooldown: no flood


def test_unknown_halts_after_the_grace():
    p, _, clock = make(on_unknown="halt", unknown_halt_s=8.0, promo_unknown_grace_s=10.0)
    clock.t = 0
    p.decide(promo((BIG, 1495, 115)))
    clock.t = 11
    p.decide(unknown())
    clock.t = 19.5
    a = p.decide(unknown())
    assert halted(a) and captured(a, "unknown_halt")


def test_unknown_without_a_recent_promo_is_unchanged():
    p, _, clock = make(on_unknown="halt", unknown_halt_s=8.0)
    clock.t = 0
    assert captured(p.decide(unknown()), "unknown")
    clock.t = 8.5
    assert halted(p.decide(unknown()))


def test_farming_waits_promo_settle_s_before_the_next_quest_panel_tap():
    p, _, clock = make(mode="quest", promo_settle_s=3.0)
    clock.t = 50
    p.decide(promo((BIG, 1495, 115)))
    clock.t = 51
    assert not taps(p.decide(Snapshot(State.FARMING)))
    clock.t = 52.9
    assert not taps(p.decide(Snapshot(State.FARMING)))
    clock.t = 53.5
    assert taps(p.decide(Snapshot(State.FARMING)))


def test_farming_without_a_promo_taps_the_quest_panel_at_once():
    p, _, clock = make(mode="quest")
    clock.t = 1
    assert taps(p.decide(Snapshot(State.FARMING)))


# ---- config ------------------------------------------------------------------------------------

MINIMAL = """
    ldplayer_path: 'D:\\LDPlayer\\LDPlayer9'
    mode: quest
"""


def write(tmp_path, text):
    p = tmp_path / "bot.yaml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_promo_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert (cfg.promo_close_wait_s, cfg.promo_chain_max, cfg.promo_chain_window_s) == (
        1.5, 12, 180.0)
    assert (cfg.promo_same_close_max, cfg.promo_back_max) == (3, 2)
    assert (cfg.promo_unknown_grace_s, cfg.promo_settle_s) == (10.0, 3.0)


FLOAT_KEYS = ("promo_close_wait_s", "promo_chain_window_s", "promo_unknown_grace_s",
              "promo_settle_s")
INT_KEYS = ("promo_chain_max", "promo_same_close_max", "promo_back_max")


@pytest.mark.parametrize("key,bad", [
    *[(k, b) for k in FLOAT_KEYS for b in ("0", "-1", "x", "true")],
    *[(k, b) for k in ("promo_chain_max", "promo_same_close_max") for b in ("0", "-2")],
    *[(k, b) for k in INT_KEYS for b in ("2.5", "'3'", "true")],
    ("promo_back_max", "-1"),
])
def test_promo_keys_validated(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write(tmp_path, MINIMAL + f"    {key}: {bad}\n"))


def test_promo_keys_accept_valid_values(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL + "    promo_close_wait_s: 2\n"
                                                "    promo_chain_max: 1\n"
                                                "    promo_chain_window_s: 30\n"
                                                "    promo_same_close_max: 1\n"
                                                "    promo_back_max: 0\n"
                                                "    promo_unknown_grace_s: 5\n"
                                                "    promo_settle_s: 1.5\n"))
    assert (cfg.promo_close_wait_s, cfg.promo_chain_max, cfg.promo_chain_window_s,
            cfg.promo_same_close_max, cfg.promo_back_max, cfg.promo_unknown_grace_s,
            cfg.promo_settle_s) == (2.0, 1, 30.0, 1, 0, 5.0, 1.5)


def test_example_config_lists_the_promo_keys():
    text = (ROOT / "config" / "bot.example.yaml").read_text(encoding="utf-8")
    for key in (*FLOAT_KEYS, *INT_KEYS):
        assert key in text, key
