"""Personal boss quest (D27) + auto-equip (D26): real frames, detector priority, policy, config.
Real-frame tests skip when tests/frames is absent."""
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import (Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Tap,
                              Wait)
from bot.ui_points import DEFAULT_POINTS
from bot.vision.templates import TEMPLATE_SPECS, Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"
PKG = "com.efun.aerxjhw.sea.ld"

have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")

# template -> frames where it must be found (and nowhere else among all local frames)
HITS = {
    "boss_result_title": {"boss_result1"},
    "boss_fight_title": {"boss_fight1"},
    "boss_page_def_label": {"boss_page1", "boss_page_def32_51", "th_boss_def191_391", "th_boss_def32_50"},
    "guide_boss_text": {"boss_guide1"},
    # the same popup also opens over the character screen (menu1: "ใส่อุปกรณ์ทันที (4)")
    "equip_offer_button": {"boss_result1", "menu1"},
}
# The X is drawn identically on the "ใช้ด่วน" quick-use popup (at x=1355 vs 1380 here), so
# equip_offer_close alone cannot tell the popups apart: it is only looked up once the offer
# button has decided the state.
EQUIP_X_FRAMES = {"boss_result1", "menu1", "dungeon_equip_variant1"}  # variant: button "ติดตั้งเดี๋ยวนี้"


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
def detector(library):
    return Detector(library, PKG)


def fresh(library):
    return Detector(library, PKG)


# ---- templates on real frames ------------------------------------------------------------------

def test_new_templates_have_specs_and_files():
    for name in [*HITS, "equip_offer_close"]:
        assert name in TEMPLATE_SPECS, name
        assert (TEMPLATES / f"{name}.png").is_file(), name
    assert TEMPLATE_SPECS["boss_fight_title"].pre == "white"
    assert TEMPLATE_SPECS["guide_boss_text"].pre == "white"
    assert TEMPLATE_SPECS["equip_offer_close"].pre == "white"


@have_frames
@pytest.mark.parametrize("name", sorted(HITS))
def test_template_found_only_in_its_own_frame(library, frames, name):
    for frame, img in frames.items():
        m = library.find(img, name)
        if frame in HITS[name]:
            assert m is not None, f"{name} missing in {frame}"
        else:
            assert m is None, f"{name} false positive in {frame}: {m.score:.3f}"


@have_frames
def test_equip_offer_close_is_found_on_the_offer_and_only_on_x_popups(library, frames):
    for name, img in frames.items():
        m = library.find(img, "equip_offer_close")
        if name in EQUIP_X_FRAMES:
            assert m is not None and abs(m.x - 1380) <= 10 and abs(m.y - 423) <= 10, name
        elif m is not None:  # the quick-use popup's identical X, 25 px further left
            assert library.find(img, "quick_use_title") is not None, name
            assert abs(m.x - 1355) <= 10, name


@have_frames
def test_boss_result_and_dungeon_result_titles_are_told_apart_by_text(library, frames):
    assert library.find(frames["boss_result1"], "dungeon_result_title") is None
    assert library.find(frames["dungeon_result1"], "boss_result_title") is None
    assert library.find(frames["boss_result1"], "boss_result_title") is not None
    assert library.find(frames["dungeon_result1"], "dungeon_result_title") is not None


@have_frames
def test_quick_use_popup_and_equip_offer_are_told_apart_both_ways(library, frames):
    quick = [n for n, f in frames.items() if library.find(f, "quick_use_title") is not None]
    assert quick, "no local frame has the quick-use popup"
    for n in quick:
        assert library.find(frames[n], "equip_offer_button") is None, n
        assert fresh(library).detect(frames[n], PKG).state is not State.EQUIP_OFFER, n
    assert library.find(frames["boss_result1"], "quick_use_title") is None


# ---- detector on real frames -------------------------------------------------------------------

@have_frames
def test_guide_frame_is_a_guide_hint_naming_the_boss_icon(library, frames):
    s = fresh(library).detect(frames["boss_guide1"], PKG)
    assert s.state is State.GUIDE_HINT
    assert "guide_boss_text" in s.matches


@have_frames
def test_boss_page_frame_is_boss_page_and_reads_def_after_two_equal_readings(library, frames):
    det = fresh(library)
    first = det.detect(frames["boss_page1"], PKG)
    assert first.state is State.BOSS_PAGE
    assert first.boss_def == (None, None)
    second = det.detect(frames["boss_page1"], PKG)
    assert second.state is State.BOSS_PAGE
    assert second.boss_def == (87, 114)


@have_frames
def test_boss_fight_frame_is_in_boss_fight(library, frames):
    assert fresh(library).detect(frames["boss_fight1"], PKG).state is State.IN_BOSS_FIGHT


@have_frames
def test_boss_result_frame_is_the_equip_offer_first(library, frames):
    s = fresh(library).detect(frames["boss_result1"], PKG)
    assert s.state is State.EQUIP_OFFER
    btn, close = s.matches["equip_offer_button"], s.matches["equip_offer_close"]
    # the template is the text without the changing "(n)", so its centre sits ~17 px left of
    # the button's centre (1217,718): still well inside the button (x 1137-1297)
    assert abs(btn.x - 1217) <= 20 and abs(btn.y - 718) <= 10, btn
    assert abs(close.x - 1380) <= 10 and abs(close.y - 423) <= 10, close


@have_frames
def test_equip_popup_over_the_character_screen_is_also_an_equip_offer(library, frames):
    s = fresh(library).detect(frames["menu1"], PKG)
    assert s.state is State.EQUIP_OFFER
    assert abs(s.matches["equip_offer_button"].y - 718) <= 10
    assert abs(s.matches["equip_offer_close"].x - 1380) <= 10


@have_frames
def test_boss_result_without_the_popup_reads_boss_result(library, frames):
    img = frames["boss_result1"].copy()
    img[410:770, 1040:1400] = (20, 40, 30)  # the popup gone
    s = fresh(library).detect(img, PKG)
    assert s.state is State.BOSS_RESULT


@have_frames
@pytest.mark.parametrize("name,state", [
    ("dungeon_result1", State.DUNGEON_RESULT), ("dungeon_page1", State.DUNGEON_PAGE),
    ("indungeon1", State.IN_DUNGEON), ("indungeon3", State.IN_DUNGEON),
    ("quicklevel1", State.EVENT_POPUP),
])
def test_dungeon_frames_keep_their_states(library, frames, name, state):
    assert fresh(library).detect(frames[name], PKG).state is state


@have_frames
def test_boss_def_is_only_read_on_the_boss_page(library, frames):
    det = fresh(library)
    for _ in range(2):
        s = det.detect(frames["boss_fight1"], PKG)
    assert s.boss_def is None


# ---- detector priority (fake library) ----------------------------------------------------------

class FakeLibrary:
    def __init__(self, present=()):
        self.present = set(present)

    def find(self, frame, name, threshold=None):
        return Match(100, 100, 0.99) if name in self.present else None


BLANK = np.full((900, 1600, 3), (30, 40, 30), np.uint8)


def detect(present, def_reader=None, guide=False, n=1):
    kw = {"def_reader": def_reader} if def_reader is not None else {}
    det = Detector(FakeLibrary(present), PKG,
                   guide_finder=(lambda f: Match(5, 5, 1.0)) if guide else (lambda f: None),
                   exp_reader=lambda f, lib: None, **kw)
    out = [det.detect(BLANK, PKG) for _ in range(n)]
    return out[-1]


@pytest.mark.parametrize("present,state", [
    ({"boss_fight_title", "cutscene_skip", "auto_mode_title", "menu_back_arrow"},
     State.IN_BOSS_FIGHT),
    ({"boss_result_title", "cutscene_skip", "menu_back_arrow", "event_popup_close"},
     State.BOSS_RESULT),
    ({"boss_page_def_label", "event_popup_close", "menu_back_arrow"}, State.BOSS_PAGE),
    ({"equip_offer_button", "boss_result_title", "dungeon_result_title", "event_popup_close",
      "menu_back_arrow", "mount_choice_button", "jigsaw_instruction", "cutscene_skip"},
     State.EQUIP_OFFER),
    ({"equip_offer_button", "revive_title"}, State.DEAD),
    ({"equip_offer_button", "faction_choice"}, State.CHOICE_REQUIRED),
    ({"equip_offer_button", "quit_confirm_text"}, State.QUIT_CONFIRM),
    ({"equip_offer_button", "load_fail_text"}, State.LOAD_FAILED),
])
def test_priority_of_the_boss_and_equip_states(present, state):
    assert detect(present).state is state


def test_boss_page_outranks_its_own_guide_bubble():
    assert detect({"boss_page_def_label"}, guide=True).state is State.BOSS_PAGE


def test_boss_guide_text_is_collected_on_a_guide_bubble():
    s = detect({"guide_boss_text"}, guide=True)
    assert s.state is State.GUIDE_HINT and "guide_boss_text" in s.matches


def test_boss_guide_text_alone_is_a_guide_hint_even_when_the_shape_finder_misses():
    s = detect({"guide_boss_text"}, guide=False)
    assert s.state is State.GUIDE_HINT and "guide_boss_text" in s.matches


def test_equip_offer_close_is_looked_up_with_the_offer():
    s = detect({"equip_offer_button", "equip_offer_close"})
    assert set(s.matches) >= {"equip_offer_button", "equip_offer_close"}


def test_detector_stabilises_the_def_reading_and_reads_only_on_the_boss_page():
    calls = []

    def reader(frame):
        calls.append(1)
        return (87, 114)

    s1 = detect({"boss_page_def_label"}, reader)
    assert s1.boss_def == (None, None)
    assert Snapshot(State.FARMING).boss_def is None
    det = Detector(FakeLibrary({"boss_page_def_label"}), PKG, guide_finder=lambda f: None,
                   exp_reader=lambda f, lib: None, def_reader=reader)
    assert det.detect(BLANK, PKG).boss_def == (None, None)
    assert det.detect(BLANK, PKG).boss_def == (87, 114)
    n = len(calls)
    other = Detector(FakeLibrary({"hud_caret"}), PKG, guide_finder=lambda f: None,
                     exp_reader=lambda f, lib: None, def_reader=reader)
    assert other.detect(BLANK, PKG).boss_def is None
    assert len(calls) == n  # not read outside the boss page


# ---- policy ------------------------------------------------------------------------------------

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


def snap(state, **kw):
    return Snapshot(state, **kw)


def page(rec=87, cur=114):
    return Snapshot(State.BOSS_PAGE, boss_def=(rec, cur))


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def waits(actions):
    return [a.seconds for a in actions if isinstance(a, Wait)]


def halted(actions):
    return any(isinstance(a, Halt) for a in actions)


def captured(actions, reason):
    return any(isinstance(a, Capture) and a.reason == reason for a in actions)


def test_ui_points_for_the_boss_and_equip_flow():
    assert DEFAULT_POINTS["boss_icon"] == (1259, 60)
    assert DEFAULT_POINTS["boss_enter"] == (1312, 830)
    assert DEFAULT_POINTS["boss_page_back"] == (45, 45)
    assert DEFAULT_POINTS["boss_result_exit"] == (800, 650)
    assert DEFAULT_POINTS["equip_offer_close"] == (1380, 423)
    # the only equip point is the close X: the "equip now" button is never a remembered point
    assert [n for n in DEFAULT_POINTS if "equip" in n] == ["equip_offer_close"]


def test_no_boss_point_lies_on_the_in_fight_exit_button():
    # the in-fight "ออก" is top-right (~1480,45): tapping it abandons the fight
    for name, (x, y) in DEFAULT_POINTS.items():
        if name.startswith("boss_"):
            assert not (abs(x - 1480) < 80 and abs(y - 45) < 60), name


def test_guide_boss_text_taps_the_boss_icon():
    p, cfg, _ = make()
    s = snap(State.GUIDE_HINT, matches={"guide_bubble": Match(1250, 172, 0.9, 270, 55),
                                        "guide_boss_text": Match(1250, 172, 0.9)})
    actions = p.decide(s)
    assert taps(actions) == [cfg.point("boss_icon")] == [(1259, 60)]


def test_boss_page_outside_quest_mode_backs_out():
    p, cfg, _ = make(mode="level")
    actions = p.decide(page())
    assert taps(actions) == [cfg.point("boss_page_back")] == [(45, 45)]
    assert (1312, 830) not in taps(actions)


def test_boss_page_taps_enter_when_def_is_enough():
    p, cfg, _ = make()
    actions = p.decide(page(87, 114))
    assert taps(actions) == [cfg.point("boss_enter")] == [(1312, 830)]
    assert waits(actions) and not halted(actions)


def test_boss_page_margin_boundary():
    p, _, _ = make(boss_def_margin=5)
    a = p.decide(page(100, 104))
    assert halted(a) and captured(a, "boss_def_low") and not taps(a)
    p, _, _ = make(boss_def_margin=5)
    assert taps(p.decide(page(100, 105))) == [(1312, 830)]


def test_boss_page_equal_def_is_enough_with_margin_zero():
    p, _, _ = make()
    assert taps(p.decide(page(100, 100))) == [(1312, 830)]


def test_boss_page_halts_when_def_is_low():
    p, _, _ = make()
    a = p.decide(page(114, 87))
    assert halted(a) and captured(a, "boss_def_low") and not taps(a)


@pytest.mark.parametrize("bad", [(None, 114), (87, None), (None, None), None])
def test_boss_page_never_taps_while_unsure_then_halts(bad):
    p, _, clock = make(boss_def_unsure_max=5)
    s = Snapshot(State.BOSS_PAGE, boss_def=bad)
    for i in range(4):
        clock.t = i
        a = p.decide(s)
        assert not taps(a) and not halted(a)
    clock.t = 5
    a = p.decide(s)
    assert halted(a) and captured(a, "boss_def_unsure") and not taps(a)


def test_boss_page_unsure_streak_resets_on_a_good_reading_and_off_the_page():
    p, _, clock = make(boss_def_unsure_max=3, boss_enter_max_taps=9)
    bad = Snapshot(State.BOSS_PAGE, boss_def=(None, None))
    for _ in range(2):
        assert not halted(p.decide(bad))
    assert taps(p.decide(page()))  # good reading: tap, streak reset
    for _ in range(2):
        assert not halted(p.decide(bad))
    p.decide(snap(State.FARMING))  # left the page
    for _ in range(2):
        assert not halted(p.decide(bad))


def test_boss_enter_loop_halts_after_max_taps():
    p, _, clock = make(boss_enter_max_taps=2)
    assert taps(p.decide(page()))
    clock.t = 6
    assert taps(p.decide(page()))
    clock.t = 12
    a = p.decide(page())
    assert halted(a) and not taps(a) and captured(a, "boss_enter_stuck")


def test_reaching_the_fight_resets_the_enter_taps():
    p, _, clock = make(boss_enter_max_taps=2)
    p.decide(page())
    clock.t = 6
    p.decide(snap(State.IN_BOSS_FIGHT))
    clock.t = 10
    for i in range(2):
        clock.t += 6
        assert taps(p.decide(page()))


def test_in_boss_fight_never_taps_for_the_whole_window():
    p, _, clock = make(boss_fight_max_s=120)
    for t in range(0, 121, 5):
        clock.t = t
        assert p.decide(snap(State.IN_BOSS_FIGHT)) == []


def test_boss_fight_overrun_captures_and_halts():
    p, _, clock = make(boss_fight_max_s=120)
    p.decide(snap(State.IN_BOSS_FIGHT))
    clock.t = 121
    a = p.decide(snap(State.IN_BOSS_FIGHT))
    assert halted(a) and captured(a, "boss_overrun") and not taps(a)


def test_boss_window_starts_at_the_enter_tap():
    p, _, clock = make(boss_fight_max_s=120)
    p.decide(page())
    clock.t = 121
    assert halted(p.decide(snap(State.IN_BOSS_FIGHT)))


def test_boss_window_blocks_quest_panel_wake_tap_and_back():
    p, cfg, clock = make(quest_tap_interval_s=15, on_unknown="recover", unknown_back_s=20,
                         unknown_restart_s=90)
    p.decide(snap(State.IN_BOSS_FIGHT))
    clock.t = 30
    assert p.decide(snap(State.FARMING)) == []
    assert p.decide(snap(State.AUTO_MODE)) == []
    seen = []
    for t in (31, 60, 100):
        clock.t = t
        seen += p.decide(snap(State.UNKNOWN))
    assert not any(isinstance(a, (Back, Tap, StopApp, StartApp, Halt)) for a in seen)


def test_boss_window_blocks_the_idle_wake_in_other_modes():
    p, cfg, clock = make(mode="level", auto_idle_wake_s=10.0)
    p.decide(snap(State.IN_BOSS_FIGHT))
    from bot.vision.exp_box import ExpReading
    auto = Snapshot(State.AUTO_MODE, exp=ExpReading(0, 0, Match(0, 0, 1.0)))
    for t in (1, 50, 100):
        clock.t = t
        assert p.decide(auto) == []


def test_boss_result_taps_exit_and_clears_the_window():
    p, cfg, clock = make(quest_tap_interval_s=15, boss_enter_max_taps=2)
    p.decide(page())
    clock.t = 6
    p.decide(page())
    clock.t = 10
    p.decide(snap(State.IN_BOSS_FIGHT))
    clock.t = 60
    a = p.decide(snap(State.BOSS_RESULT))
    assert taps(a) == [cfg.point("boss_result_exit")] == [(800, 650)] and waits(a)
    clock.t = 65
    assert taps(p.decide(snap(State.FARMING))) == [cfg.point("quest_panel")]  # window over
    clock.t = 70
    assert taps(p.decide(page()))  # counters reset: not "stuck"


def test_death_inside_the_boss_window_halts_and_never_revives():
    p, _, clock = make()
    p.decide(snap(State.IN_BOSS_FIGHT))
    clock.t = 5
    a = p.decide(snap(State.DEAD))
    assert halted(a) and captured(a, "boss_death") and not taps(a)


def test_death_outside_the_boss_window_is_unchanged():
    p, cfg, clock = make()
    assert taps(p.decide(snap(State.DEAD))) == [cfg.point("revive_spawn")]
    p, cfg, clock = make(boss_fight_max_s=120)
    p.decide(snap(State.IN_BOSS_FIGHT))
    clock.t = 500
    a = p.decide(snap(State.DEAD))
    assert taps(a) == [cfg.point("revive_spawn")] and not halted(a)


# ---- equip offer -------------------------------------------------------------------------------

def offer(btn=(1210, 722), close=(1379, 424)):
    m = {}
    if btn:
        m["equip_offer_button"] = Match(*btn, 0.99)
    if close:
        m["equip_offer_close"] = Match(*close, 0.99)
    return Snapshot(State.EQUIP_OFFER, matches=m)


def test_equip_offer_taps_the_matched_button_not_a_remembered_point():
    p, cfg, _ = make()
    a = p.decide(offer())
    assert taps(a) == [(1210, 722)]
    assert [x.label for x in a if isinstance(x, Tap)] == ["equip_now"]
    assert waits(a) == [2.0]


def test_equip_offer_without_button_match_only_closes():
    p, _, _ = make()
    a = p.decide(offer(btn=None))
    assert taps(a) == [(1379, 424)]
    a = make()[0].decide(offer(btn=None, close=None))
    assert taps(a) == [DEFAULT_POINTS["equip_offer_close"]]


def test_equip_offer_with_auto_equip_off_closes_with_the_matched_x():
    p, _, _ = make(auto_equip=False)
    assert taps(p.decide(offer())) == [(1379, 424)]


def test_equip_offer_works_in_every_mode():
    for mode in ("level", "monster", "quest"):
        assert taps(make(mode)[0].decide(offer())) == [(1210, 722)]


def test_equip_loop_guard_switches_to_close_and_forgets_old_taps():
    p, _, clock = make(equip_max_taps=2, equip_window_s=300)
    for t in (0, 10):
        clock.t = t
        assert taps(p.decide(offer())) == [(1210, 722)]
    clock.t = 20
    assert taps(p.decide(offer())) == [(1379, 424)]
    clock.t = 400
    assert taps(p.decide(offer())) == [(1210, 722)]


def test_equip_close_repeat_halts():
    p, _, clock = make(auto_equip=False, equip_offer_close_max=3)
    for i in range(3):
        clock.t = i
        a = p.decide(offer())
        assert taps(a) and not halted(a)
    clock.t = 3
    a = p.decide(offer())
    assert halted(a) and captured(a, "equip_offer_stuck") and not taps(a)


def test_equip_close_streak_resets_when_the_popup_goes_away():
    p, _, clock = make(auto_equip=False, equip_offer_close_max=2)
    for _ in range(3):
        for _ in range(2):
            assert not halted(p.decide(offer()))
        p.decide(snap(State.FARMING))


def test_equip_actions_never_press_back_or_touch_the_bag():
    p, _, clock = make(equip_max_taps=1)
    allowed = {(1210, 722), (1379, 424), DEFAULT_POINTS["equip_offer_close"]}
    for i, s in enumerate([offer(), offer(), offer(btn=None), offer(btn=None, close=None)]):
        clock.t = i
        for a in p.decide(s):
            assert not isinstance(a, (Back, StopApp, StartApp))
            if isinstance(a, Tap):
                assert (a.x, a.y) in allowed


# ---- config ------------------------------------------------------------------------------------

MINIMAL = """
    ldplayer_path: 'D:\\LDPlayer\\LDPlayer9'
    mode: quest
"""


def write(tmp_path, text):
    p = tmp_path / "bot.yaml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_boss_and_equip_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert (cfg.boss_fight_max_s, cfg.boss_enter_max_taps) == (120.0, 2)
    assert (cfg.boss_def_margin, cfg.boss_def_unsure_max) == (0, 5)
    assert cfg.auto_equip is True
    assert (cfg.equip_max_taps, cfg.equip_window_s, cfg.equip_offer_close_max) == (5, 300.0, 3)


@pytest.mark.parametrize("key,bad", [
    ("boss_fight_max_s", "abc"), ("boss_fight_max_s", "40"), ("boss_fight_max_s", "10"),
    ("boss_enter_max_taps", "'2'"), ("boss_enter_max_taps", "1.5"), ("boss_enter_max_taps", "0"),
    ("boss_def_margin", "-1"), ("boss_def_margin", "1.5"), ("boss_def_margin", "'0'"),
    ("boss_def_unsure_max", "0"), ("boss_def_unsure_max", "2.5"),
    ("auto_equip", "'yes'"), ("auto_equip", "1"), ("auto_equip", "0"),
    ("equip_max_taps", "0"), ("equip_max_taps", "2.5"),
    ("equip_window_s", "0"), ("equip_window_s", "x"),
    ("equip_offer_close_max", "0"), ("equip_offer_close_max", "'3'"),
])
def test_boss_and_equip_keys_validated(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write(tmp_path, MINIMAL + f"    {key}: {bad}\n"))


def test_boss_and_equip_keys_accept_valid_values(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL + "    boss_fight_max_s: 41\n"
                                                "    boss_enter_max_taps: 1\n"
                                                "    boss_def_margin: 10\n"
                                                "    boss_def_unsure_max: 2\n"
                                                "    auto_equip: false\n"
                                                "    equip_max_taps: 1\n"
                                                "    equip_window_s: 60\n"
                                                "    equip_offer_close_max: 1\n"))
    assert (cfg.boss_fight_max_s, cfg.boss_enter_max_taps, cfg.boss_def_margin) == (41.0, 1, 10)
    assert (cfg.boss_def_unsure_max, cfg.auto_equip, cfg.equip_max_taps) == (2, False, 1)
    assert (cfg.equip_window_s, cfg.equip_offer_close_max) == (60.0, 1)
