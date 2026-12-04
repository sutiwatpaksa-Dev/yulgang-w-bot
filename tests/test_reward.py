"""Reward dialogs (D32): the "ยินดีด้วยได้รับ" dialog (any dungeon/offline/pet reward) and the
offline-reward window ("บอท" > "รับ").

The bot taps ONLY the position of a template matched in that very frame, from a fixed set per
state: never a remembered ui point, never Back, never the stacked quick-use popup's "ใช้", never
anything right of x=950 except the window's own matched close-X. Real-frame tests skip when
tests/frames is absent."""
import random
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot import notify
from bot.config import BotConfig, ConfigError, load_config
from bot.notify import EventDeriver
from bot.states.detector import (OFFLINE_EXTRAS, PRIORITY, REWARD_BUTTONS, Detector)
from bot.states.policy import Policy
from bot.states.types import (IN_GAME_STATES, OUT_OF_GAME_STATES, Back, Capture, Halt, Snapshot,
                              State, Tap, Wait, is_in_game)
from bot.ui_points import DEFAULT_POINTS
from bot.vision.templates import TEMPLATE_SPECS, Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"
PKG = "com.efun.aerxjhw.sea.ld"

have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")

CLOSE, CONFIRM = "reward_btn_close", "reward_btn_confirm"
LABEL, CLAIM = "offline_reward_label", "offline_claim_button"
DIALOG_X = "promo_close_dialog"
NAMES = (CLOSE, CONFIRM, LABEL, CLAIM)
# template -> the only frames showing it
HITS = {CLOSE: {"dungeon_result1"}, CONFIRM: {"reward_result2", "dungeon_result_pet1", "th_stall_needs_card1", "th_stall_needs_card2"},
        LABEL: {"offline_reward1"}, CLAIM: {"offline_reward1"}}
USE_XY = (1233, 655)  # the stacked quick-use popup's "ใช้"


@pytest.fixture(scope="module")
def library():
    return TemplateLibrary(TEMPLATES)


@pytest.fixture(scope="module")
def frames():
    out = {}
    for p in FRAMES.glob("*.png"):
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            out[p.stem] = img
    return out


@pytest.fixture(scope="module")
def scores(library, frames):
    return {n: {f: (lambda m: m.score if m else -1.0)(library.find(img, n, threshold=-1.0))
                for f, img in frames.items()} for n in NAMES}


def fresh(library):
    return Detector(library, PKG)


# ---- templates on real frames ------------------------------------------------------------------

def test_templates_and_specs_exist():
    for n in NAMES:
        assert n in TEMPLATE_SPECS, n
        assert (TEMPLATES / f"{n}.png").is_file(), n
        assert TEMPLATE_SPECS[n].pre == "white", n
    # no roi may reach the paid "ไปเปิดใช้ >>" link (~x 1090-1190) or the quick-use popup
    for n in (CLOSE, CONFIRM, CLAIM):
        assert TEMPLATE_SPECS[n].roi[2] <= 950, n
    assert TEMPLATE_SPECS[LABEL].roi == (430, 240, 1180, 320)
    assert not (TEMPLATES / "offline_go_link.png").exists()


@have_frames
@pytest.mark.parametrize("name", NAMES)
def test_template_found_only_in_the_frames_that_show_it(library, frames, name):
    for frame, img in frames.items():
        m = library.find(img, name)
        if frame in HITS[name]:
            assert m is not None, f"{name} missing in {frame}"
        else:
            assert m is None, f"{name} false positive in {frame}: {m.score:.3f}"


@have_frames
@pytest.mark.parametrize("name", NAMES)
def test_score_gap_is_wide(scores, name):
    hit = min(scores[name][f] for f in HITS[name])
    other = max(s for f, s in scores[name].items() if f not in HITS[name])
    thr = TEMPLATE_SPECS[name].threshold
    assert other < thr <= hit, (name, other, thr, hit)
    assert hit - other >= 0.2, (name, hit, other)


@have_frames
@pytest.mark.parametrize("frame,state,button,xy", [
    ("dungeon_result1", State.DUNGEON_RESULT, CLOSE, (800, 640)),
    ("dungeon_result_pet1", State.DUNGEON_RESULT, CONFIRM, (800, 597)),
    ("reward_result2", State.DUNGEON_RESULT, CONFIRM, (800, 642)),
])
def test_reward_frames_are_dungeon_result_with_the_button_match(library, frames, frame, state,
                                                                button, xy):
    s = fresh(library).detect(frames[frame], PKG)
    assert s.state is state, (frame, s.state)
    m = s.matches[button]
    assert abs(m.x - xy[0]) <= 8 and abs(m.y - xy[1]) <= 8, m
    assert m.x <= 950
    other = CONFIRM if button == CLOSE else CLOSE
    assert other not in s.matches
    assert CLAIM not in s.matches and LABEL not in s.matches


@have_frames
def test_pet_reward_stacked_over_the_offline_window_is_not_offline_reward(library, frames):
    s = fresh(library).detect(frames["dungeon_result_pet1"], PKG)
    assert s.state is State.DUNGEON_RESULT and LABEL not in s.matches and CLAIM not in s.matches


@have_frames
def test_offline_frame_is_offline_reward_with_the_claim_match(library, frames):
    s = fresh(library).detect(frames["offline_reward1"], PKG)
    assert s.state is State.OFFLINE_REWARD
    c = s.matches[CLAIM]
    assert abs(c.x - 800) <= 8 and abs(c.y - 726) <= 8, c
    assert CLOSE not in s.matches and CONFIRM not in s.matches


@have_frames
def test_boss_result_has_no_reward_buttons(library, frames):
    # the frame has the equip-offer popup stacked on it (EQUIP_OFFER wins): blank it as
    # tests/test_boss.py does to look at the result dialog itself
    img = frames["boss_result1"].copy()
    img[410:770, 1040:1400] = (20, 40, 30)
    s = fresh(library).detect(img, PKG)
    assert s.state is State.BOSS_RESULT
    assert not set(REWARD_BUTTONS) & set(s.matches)
    assert not set(REWARD_BUTTONS) & set(fresh(library).detect(frames["boss_result1"], PKG).matches)


@have_frames
def test_no_other_frame_becomes_offline_reward_or_gets_reward_matches(library, frames):
    for name, img in frames.items():
        s = fresh(library).detect(img, PKG)
        if name != "offline_reward1":
            assert s.state is not State.OFFLINE_REWARD, name
        if s.state is not State.DUNGEON_RESULT:
            assert not set(REWARD_BUTTONS) & set(s.matches), name
        if s.state is not State.OFFLINE_REWARD:
            assert CLAIM not in s.matches, name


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


def test_priority_offline_sits_right_after_boss_fight_title_and_below_dungeon_result():
    names = [n for n, _ in PRIORITY]
    assert (LABEL, State.OFFLINE_REWARD) in PRIORITY
    assert names.index(LABEL) == names.index("boss_fight_title") + 1
    assert names.index("dungeon_result_title") < names.index(LABEL)
    assert names.index(LABEL) < min(names.index(n) for n in (
        "promo_close_big", "promo_close_cloud", "auto_mode_title", "event_popup_close",
        "quick_use_title", "promo_close_dialog"))
    assert not {CLOSE, CONFIRM, CLAIM} & set(names)  # extras never decide a state


def test_reward_dialog_outranks_the_offline_window_which_outranks_promo_and_quick_use():
    assert detect({"dungeon_result_title", LABEL}).state is State.DUNGEON_RESULT
    for lower in ("promo_close_big", "promo_close_cloud", "auto_mode_title", "event_popup_close",
                  "quick_use_title", "promo_close_dialog", "hud_caret", "cutscene_skip"):
        assert detect({LABEL, lower}, guide=True).state is State.OFFLINE_REWARD, lower
    assert detect({LABEL, "boss_fight_title"}).state is State.IN_BOSS_FIGHT
    assert detect({LABEL, "disconnect_title"}).state is State.DISCONNECTED


def test_extras_are_collected_only_in_their_own_state():
    s = detect({"dungeon_result_title", CONFIRM, CLOSE, CLAIM, DIALOG_X})
    assert s.state is State.DUNGEON_RESULT
    assert CONFIRM in s.matches and CLOSE in s.matches and CLAIM not in s.matches
    s = detect({LABEL, CLAIM, DIALOG_X, CONFIRM, CLOSE})
    assert s.state is State.OFFLINE_REWARD
    assert CLAIM in s.matches and DIALOG_X in s.matches
    assert CONFIRM not in s.matches and CLOSE not in s.matches
    s = detect({"quick_use_title", CLAIM, CONFIRM, CLOSE})
    assert s.state is State.POPUP_QUICKUSE
    assert not {CLAIM, CONFIRM, CLOSE} & set(s.matches)
    s = detect({"hud_caret", CLAIM, CONFIRM, CLOSE})
    assert s.state is State.FARMING and not {CLAIM, CONFIRM, CLOSE} & set(s.matches)
    assert REWARD_BUTTONS == (CONFIRM, CLOSE)
    assert OFFLINE_EXTRAS == (CLAIM, DIALOG_X)


# ---- policy helpers ----------------------------------------------------------------------------

class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(mode="level", **kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def step(p, clock, t, snap):
    clock.t = t
    return p.decide(snap)


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def captures(actions):
    return [a.reason for a in actions if isinstance(a, Capture)]


def halted(actions):
    return any(isinstance(a, Halt) for a in actions)


def waits(actions):
    return [a.seconds for a in actions if isinstance(a, Wait)]


def rw(name=CLOSE, xy=(800, 640), extra=None):
    m = {"dungeon_result_title": Match(800, 315, 0.99)}
    if name is not None:
        m[name] = Match(xy[0], xy[1], 0.99)
    m.update(extra or {})
    return Snapshot(State.DUNGEON_RESULT, matches=m)


def off(claim=(800, 726), x=(1320, 135), quickuse=True):
    m = {LABEL: Match(664, 278, 0.99)}
    if claim is not None:
        m[CLAIM] = Match(claim[0], claim[1], 0.99)
    if x is not None:
        m[DIALOG_X] = Match(x[0], x[1], 0.99)
    if quickuse:
        m["quick_use_title"] = Match(1233, 465, 0.99)
    return Snapshot(State.OFFLINE_REWARD, matches=m)


# ---- policy: reward dialog -----------------------------------------------------------------------

def test_reward_dialog_taps_the_matched_button_position_then_waits():
    p, _, clock = make()
    a = step(p, clock, 0, rw(CONFIRM, (777, 601)))
    assert taps(a) == [(777, 601)] and waits(a) == [2.0]
    assert not halted(a) and not any(isinstance(x, Back) for x in a)
    a = step(p, clock, 10, rw(CLOSE, (812, 655)))
    assert taps(a) == [(812, 655)]


def test_the_first_matched_reward_button_wins_confirm_before_close():
    p, _, clock = make()
    snap = rw(CLOSE, (800, 640), extra={CONFIRM: Match(790, 597, 0.99)})
    assert taps(step(p, clock, 0, snap)) == [(790, 597)]


def test_there_is_no_remembered_point_for_the_reward_dialog():
    assert "dungeon_result_close" not in DEFAULT_POINTS
    cfg = BotConfig(ldplayer_path=r"D:\LD")
    with pytest.raises(KeyError):
        cfg.point("dungeon_result_close")


def test_no_button_matched_means_no_tap_then_capture_and_halt_after_20_s():
    p, cfg, clock = make()
    assert cfg.reward_no_button_s == 20.0
    for t in (0, 5, 10, 19):
        a = step(p, clock, t, rw(None))
        assert a == [], t
    a = step(p, clock, 20, rw(None))
    assert halted(a) and captures(a) == ["reward_no_button"] and not taps(a)


def test_the_no_button_timer_restarts_when_a_button_shows_up():
    p, _, clock = make()
    step(p, clock, 0, rw(None))
    assert taps(step(p, clock, 15, rw(CLOSE)))
    assert step(p, clock, 30, rw(None)) == []
    assert not halted(step(p, clock, 49, rw(None)))
    assert halted(step(p, clock, 50, rw(None)))


def test_a_button_right_of_x_950_is_never_tapped():
    p, _, clock = make()
    a = step(p, clock, 0, rw(CLOSE, (1233, 655)))
    assert not taps(a)
    a = step(p, clock, 21, rw(CONFIRM, (1000, 600)))
    assert not taps(a) and halted(a)


def test_loop_guard_halts_after_6_taps_within_60_s():
    p, cfg, clock = make()
    assert (cfg.reward_max_taps, cfg.reward_window_s) == (6, 60.0)
    for i in range(6):
        a = step(p, clock, i * 5, rw())
        assert taps(a) and not halted(a), i
    a = step(p, clock, 30, rw())
    assert halted(a) and captures(a) == ["reward_loop"] and not taps(a)


def test_loop_guard_forgets_taps_older_than_the_window():
    p, _, clock = make()
    for i in range(6):
        step(p, clock, i, rw())
    a = step(p, clock, 100, rw())
    assert taps(a) and not halted(a)


def test_dungeon_result_still_resets_the_dungeon_state():
    p, _, clock = make(mode="quest", event_go_max=3)
    go = Snapshot(State.EVENT_POPUP, matches={"event_go_button": Match(1262, 355, 0.99),
                                              "event_popup_close": Match(1455, 140, 0.99)})
    for i in range(3):
        step(p, clock, i, go)
    step(p, clock, 10, rw())
    assert not halted(step(p, clock, 20, go))


# ---- policy: offline reward ----------------------------------------------------------------------

def test_offline_window_taps_the_claim_button_where_it_matched_and_waits():
    p, _, clock = make()
    a = step(p, clock, 0, off(claim=(803, 722)))
    assert taps(a) == [(803, 722)] and waits(a) == [2.0]
    assert not any(isinstance(x, Back) for x in a)


def test_after_the_claim_tap_the_window_is_not_tapped_again_while_waiting_for_the_result():
    p, _, clock = make()
    step(p, clock, 0, off())
    for t in (2, 5, 10, 20, 29):
        assert taps(step(p, clock, t, off())) == [], t


def test_full_offline_flow_claim_then_confirm_then_close_x_only():
    p, _, clock = make()
    assert taps(step(p, clock, 0, off())) == [(800, 726)]
    a = step(p, clock, 3, rw(CONFIRM, (800, 597)))
    assert taps(a) == [(800, 597)]
    a = step(p, clock, 6, off())  # the window is still there, the claim button too
    assert taps(a) == [(1320, 135)]  # only the matched X, never the claim button again
    assert [x.label for x in a if isinstance(x, Tap)] and USE_XY not in taps(a)


def test_a_reward_dialog_long_after_the_claim_tap_does_not_count_as_claimed():
    p, _, clock = make()
    step(p, clock, 0, off())
    step(p, clock, 45, rw(CONFIRM, (800, 597)))  # 45 s later: not the claim's result
    a = step(p, clock, 50, off())
    assert taps(a) == [(800, 726)]  # still nothing claimed: claim again


def test_no_claim_button_waits_offline_no_button_s_then_closes_with_the_matched_x():
    p, cfg, clock = make()
    assert cfg.offline_no_button_s == 15.0
    for t in (0, 5, 14):
        assert taps(step(p, clock, t, off(claim=None))) == [], t
    assert taps(step(p, clock, 15, off(claim=None))) == [(1320, 135)]


def test_nothing_matched_means_no_tap_and_capture_plus_halt_after_offline_no_button_s():
    p, _, clock = make()
    for t in (0, 5, 14):
        a = step(p, clock, t, off(claim=None, x=None))
        assert not taps(a) and not halted(a), t
    a = step(p, clock, 16, off(claim=None, x=None))
    assert halted(a) and "offline_no_button" in captures(a) and not taps(a)


def test_claimed_but_no_x_matched_never_taps_and_halts_after_offline_no_button_s():
    p, _, clock = make()
    step(p, clock, 0, off())
    step(p, clock, 3, rw(CONFIRM, (800, 597)))
    a = step(p, clock, 6, off(claim=None, x=None))
    assert not taps(a) and not halted(a)
    a = step(p, clock, 22, off(claim=None, x=None))
    assert halted(a) and not taps(a)


def test_inside_the_dungeon_window_it_captures_once_and_taps_nothing():
    p, _, clock = make(mode="quest")
    step(p, clock, 0, Snapshot(State.IN_DUNGEON))
    seen = []
    for t in (1, 3, 6, 40, 100):
        a = step(p, clock, t, off())
        assert not taps(a) and not halted(a)
        seen += captures(a)
    assert len(seen) == 1


def test_offline_guard_halts_when_more_than_3_taps_in_120_s():
    p, cfg, clock = make()
    assert (cfg.offline_max_taps) == 3
    got = []
    for t in (0, 31, 62):  # the claim is never confirmed: it is retried every 30 s
        got.append(taps(step(p, clock, t, off())))
    assert got == [[(800, 726)]] * 3
    a = step(p, clock, 93, off())
    assert halted(a) and not taps(a)


def test_offline_guard_counts_close_taps_too():
    p, _, clock = make()
    step(p, clock, 0, off())  # tap 1
    step(p, clock, 3, rw(CONFIRM, (800, 597)))
    assert taps(step(p, clock, 6, off()))  # tap 2
    assert taps(step(p, clock, 9, off()))  # tap 3
    a = step(p, clock, 12, off())
    assert halted(a) and not taps(a)
    # 120 s later the window is clear again
    p2, _, c2 = make()
    step(p2, c2, 0, off())
    step(p2, c2, 3, rw(CONFIRM, (800, 597)))
    step(p2, c2, 6, off())
    step(p2, c2, 9, off())
    assert taps(step(p2, c2, 200, off()))


def test_the_offline_episode_ends_on_farming():
    p, _, clock = make()
    step(p, clock, 0, off())
    step(p, clock, 3, rw(CONFIRM, (800, 597)))
    step(p, clock, 6, Snapshot(State.FARMING))
    # a new offline window much later is a new episode: the claim button is tapped again
    assert taps(step(p, clock, 500, off())) == [(800, 726)]


# ---- property: only matched allowed templates are ever tapped ------------------------------------

def test_property_taps_in_the_reward_states_equal_a_matched_allowed_template():
    rnd = random.Random(32)
    sentinel = (3, 3)
    pts = {name: sentinel for name in DEFAULT_POINTS}
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level", points=pts)
    clock = Clock()
    p = Policy(cfg, clock)
    allowed = {State.DUNGEON_RESULT: (CONFIRM, CLOSE), State.OFFLINE_REWARD: (CLAIM, DIALOG_X)}
    n_taps = {State.DUNGEON_RESULT: 0, State.OFFLINE_REWARD: 0}
    t = 0.0
    for _ in range(4000):
        t += rnd.choice([1, 2.5, 5, 10, 30, 120])
        clock.t = t
        r = rnd.random()
        if r < 0.08:
            p.decide(Snapshot(rnd.choice([State.FARMING, State.AUTO_MODE, State.IN_DUNGEON,
                                          State.LOADING, State.POPUP_QUICKUSE])))
            continue
        state = State.DUNGEON_RESULT if r < 0.55 else State.OFFLINE_REWARD
        m = {}
        for name in (CONFIRM, CLOSE, CLAIM):
            if rnd.random() < 0.6:
                m[name] = Match(rnd.randint(700, 1000), rnd.randint(560, 740), 0.99)
        if rnd.random() < 0.6:
            m[DIALOG_X] = Match(rnd.randint(1050, 1560), rnd.randint(60, 320), 0.99)
        for decoy, xy in (("quick_use_title", (1233, 465)), ("quickuse_close", (1355, 424)),
                          ("disconnect_confirm", (905, 618)), ("promo_close_big", (1495, 115)),
                          ("event_popup_close", (1455, 140))):
            if rnd.random() < 0.3:
                m[decoy] = Match(*xy, 0.99)
        a = p.decide(Snapshot(state, matches=m))
        allowed_pos = {(m[n].x, m[n].y): n for n in allowed[state] if n in m}
        for act in a:
            assert not isinstance(act, Back)
            if isinstance(act, Tap):
                xy = (act.x, act.y)
                n_taps[state] += 1
                assert xy in allowed_pos, (state, xy, m)
                assert xy != sentinel and xy != USE_XY
                if act.x > 950:
                    assert state is State.OFFLINE_REWARD and allowed_pos[xy] == DIALOG_X
    assert n_taps[State.DUNGEON_RESULT] > 50 and n_taps[State.OFFLINE_REWARD] > 5


# ---- states: in-game partition -------------------------------------------------------------------

def test_in_and_out_of_game_states_partition_the_enum():
    assert set(IN_GAME_STATES) | set(OUT_OF_GAME_STATES) == set(State)
    assert not set(IN_GAME_STATES) & set(OUT_OF_GAME_STATES)
    assert sum(1 for s in State if s in IN_GAME_STATES) + sum(
        1 for s in State if s in OUT_OF_GAME_STATES) == len(State)
    assert set(OUT_OF_GAME_STATES) == {
        State.NOT_RUNNING, State.ANNOUNCEMENT, State.LOGIN_ENTER, State.CHAR_SELECT,
        State.LOADING, State.DISCONNECTED, State.LOAD_FAILED, State.QUIT_CONFIRM,
        State.POPUP_QUICKUSE, State.USE_MORE, State.PROMO_WINDOW, State.CHALLENGE, State.STALLED,
        State.UNKNOWN, State.CHAR_CREATE, State.CHAR_CUSTOMIZE, State.CHAR_NAME}
    for s in (State.OFFLINE_REWARD, State.CUTSCENE, State.DUNGEON_RESULT, State.FARMING,
              State.AUTO_MODE):
        assert is_in_game(s), s
    for s in (State.POPUP_QUICKUSE, State.LOGIN_ENTER, State.DISCONNECTED):
        assert not is_in_game(s), s


# ---- notify: back_online on any in-game state -----------------------------------------------------

def _res(state):
    from bot.brain import StepResult
    return StepResult(Snapshot(state), [], None)


def _deriver(t0=0.0):
    clock = Clock(t0)
    return EventDeriver(BotConfig(ldplayer_path=r"D:\LD", mode="level"), clock), clock


@pytest.mark.parametrize("state", [State.CUTSCENE, State.DUNGEON_RESULT, State.OFFLINE_REWARD,
                                   State.FARMING, State.AUTO_MODE])
def test_back_online_fires_on_any_in_game_state(state):
    d, clock = _deriver()
    assert [e.kind for e in d.observe(_res(State.DISCONNECTED))] == ["disconnected"]
    clock.t = 40
    ev = d.observe(_res(state))
    assert [e.kind for e in ev] == ["back_online"] and ev[0].n == 40 and not d.offline


@pytest.mark.parametrize("state", [State.POPUP_QUICKUSE, State.LOGIN_ENTER, State.CHAR_SELECT,
                                   State.LOADING, State.UNKNOWN, State.PROMO_WINDOW])
def test_back_online_does_not_fire_on_out_of_game_states(state):
    d, clock = _deriver()
    d.observe(_res(State.DISCONNECTED))
    clock.t = 40
    assert [e.kind for e in d.observe(_res(state))] == []
    assert d.offline


def test_stall_detection_still_uses_only_the_healthy_states():
    assert notify.HEALTHY_STATES == (State.FARMING, State.AUTO_MODE)


# ---- policy: a cutscene ends the disconnect episode, a quick-use popup does not -------------------

def _dc(confirm=(914, 620), strip=False):
    m = {"disconnect_title": Match(800, 255, 0.99)}
    if confirm is not None:
        m["disconnect_confirm"] = Match(confirm[0], confirm[1], 0.99)
    if strip:
        m["disconnect_maint_406"] = Match(943, 347, 0.99)
    return Snapshot(State.DISCONNECTED, matches=m)


@pytest.mark.parametrize("state", [State.CUTSCENE, State.DUNGEON_RESULT, State.OFFLINE_REWARD,
                                   State.MAP_OPEN])
def test_an_in_game_state_ends_the_disconnect_episode(state):
    p, _, clock = make()
    step(p, clock, 0, _dc())
    step(p, clock, 20, _dc(strip=True))
    step(p, clock, 30, Snapshot(state, matches={"dungeon_result_title": Match(1, 1, 1.0)}))
    a = step(p, clock, 100, _dc())
    assert captures(a) == ["disconnected"] and taps(a) == [(914, 620)]
    assert not p._dc_maint


@pytest.mark.parametrize("state", [State.POPUP_QUICKUSE, State.LOGIN_ENTER, State.CHAR_SELECT,
                                   State.LOADING, State.UNKNOWN])
def test_an_out_of_game_state_keeps_the_disconnect_episode(state):
    p, _, clock = make()
    step(p, clock, 0, _dc())
    step(p, clock, 20, _dc(strip=True))
    step(p, clock, 30, Snapshot(state))
    a = step(p, clock, 100, _dc())
    assert "disconnected" not in captures(a) and p._dc_maint


def test_a_cutscene_never_clears_the_restart_back_off():
    p, _, clock = make(recovery_give_up_s=3600.0)
    step(p, clock, 0, _dc())  # failing since t=0
    step(p, clock, 5, Snapshot(State.CUTSCENE))
    a = step(p, clock, 3601, _dc(strip=True))
    assert halted(a) and "recovery_gave_up" in captures(a)


def test_a_cutscene_does_not_clear_restarts_or_load_fail_counters():
    p, _, clock = make()
    p._restarts, p._loadfail_taps = 4, 2
    p._failing_since = 0.0
    step(p, clock, 1, Snapshot(State.CUTSCENE))
    assert (p._restarts, p._loadfail_taps, p._failing_since) == (4, 2, 0.0)
    step(p, clock, 2, Snapshot(State.FARMING))
    assert (p._restarts, p._loadfail_taps, p._failing_since) == (0, 0, None)


# ---- config ----------------------------------------------------------------------------------------

def write_cfg(tmp_path, extra=""):
    p = tmp_path / "bot.yaml"
    p.write_text("ldplayer_path: 'D:\\LD'\nmode: level\n" + textwrap.dedent(extra),
                 encoding="utf-8")
    return p


def test_config_defaults():
    cfg = BotConfig(ldplayer_path=r"D:\LD")
    assert cfg.disconnect_confirm_wait_s == 2.5
    assert cfg.disconnect_retap_s == 12.0
    assert (cfg.reward_no_button_s, cfg.reward_max_taps, cfg.reward_window_s) == (20.0, 6, 60.0)
    assert (cfg.offline_no_button_s, cfg.offline_max_taps) == (15.0, 3)


def test_config_loads_valid_values(tmp_path):
    cfg = load_config(write_cfg(tmp_path, """\
        disconnect_confirm_wait_s: 3
        disconnect_retap_s: 20
        disconnect_maint_retry_s: 30
        reward_no_button_s: 30
        reward_max_taps: 2
        reward_window_s: 90
        offline_no_button_s: 25
        offline_max_taps: 4
        """))
    assert (cfg.disconnect_confirm_wait_s, cfg.disconnect_retap_s) == (3.0, 20.0)
    assert isinstance(cfg.disconnect_retap_s, float)
    assert (cfg.reward_no_button_s, cfg.reward_max_taps, cfg.reward_window_s) == (30.0, 2, 90.0)
    assert (cfg.offline_no_button_s, cfg.offline_max_taps) == (25.0, 4)


@pytest.mark.parametrize("key,bad", [
    ("disconnect_retap_s", "0"), ("disconnect_retap_s", "'x'"),
    ("disconnect_retap_s", "2.5"),     # must exceed disconnect_confirm_wait_s
    ("disconnect_retap_s", "301"),     # must not exceed disconnect_maint_retry_s (300)
    ("disconnect_confirm_wait_s", "12"),  # must be below disconnect_retap_s
    ("reward_no_button_s", "0"), ("reward_no_button_s", "'x'"),
    ("reward_max_taps", "0"), ("reward_max_taps", "1.5"), ("reward_max_taps", "true"),
    ("reward_window_s", "0"), ("reward_window_s", "-1"),
    ("offline_no_button_s", "0"), ("offline_no_button_s", "-3"),
    ("offline_max_taps", "0"), ("offline_max_taps", "2.5"), ("offline_max_taps", "'3'"),
])
def test_config_rejects_bad_values(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write_cfg(tmp_path, f"{key}: {bad}\n"))


def test_example_config_documents_the_keys():
    text = (ROOT / "config" / "bot.example.yaml").read_text(encoding="utf-8")
    for key in ("disconnect_retap_s", "reward_no_button_s", "reward_max_taps", "reward_window_s",
                "offline_no_button_s", "offline_max_taps"):
        assert f"# {key}:" in text, key
    assert "# disconnect_confirm_wait_s: 2.5" in text
