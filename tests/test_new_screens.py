"""Three screens seen on the real game (D28): the chapter title card (wait), the new-weapon-skin
reward (tap its confirm button) and the gear banner over the boss prompt (BOSS_PROMPT at once).
Real-frame tests skip when tests/frames is absent."""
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

# template -> frames where it must be found (and nowhere else among all local frames)
HITS = {
    "chapter_title_label": {"chapter_title1"},
    "skin_reward_title": {"skin_reward1"},
    "skin_reward_button": {"skin_reward1"},
}
# the dim variant of the boss prompt's "ท้าทาย" row (the row fades in under the gear banner):
# found on the gear banner and, being a looser mask, also on every frame the strict one finds
DIM_ROW = "boss_challenge_row_dim"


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


def fresh(library):
    return Detector(library, PKG)


# ---- templates on real frames ------------------------------------------------------------------

def test_new_templates_have_specs_and_files():
    for name in [*HITS, DIM_ROW]:
        assert name in TEMPLATE_SPECS, name
        assert (TEMPLATES / f"{name}.png").is_file(), name


def test_new_states_exist():
    assert State.CHAPTER_TITLE and State.SKIN_REWARD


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
def test_dim_row_found_on_the_gear_banner_and_on_the_boss_prompt_frames_only(library, frames):
    hits = {n for n, img in frames.items() if library.find(img, DIM_ROW) is not None}
    strict = {n for n, img in frames.items()
              if library.find(img, "boss_challenge_row") is not None}
    assert "gear_banner1" in hits
    # nothing beyond the strict row's frames plus the gear banner
    assert hits <= strict | {"gear_banner1"}, hits - strict - {"gear_banner1"}


@have_frames
def test_chapter_label_is_not_on_other_chapter_like_frames_in_the_cutscene_roi(library, frames):
    # the card sits in the middle of the screen: nothing in the cutscene skip's ROI is touched
    spec = TEMPLATE_SPECS["chapter_title_label"]
    assert spec.roi[0] >= 400 and spec.roi[2] <= 1200 and spec.roi[1] < 200
    assert library.find(frames["chapter_title1"], "cutscene_skip") is None
    assert library.find(frames["skin_reward1"], "cutscene_skip") is None
    assert library.find(frames["gear_banner1"], "cutscene_skip") is None


# ---- detector on real frames -------------------------------------------------------------------

@have_frames
def test_chapter_title_frame_is_chapter_title(library, frames):
    s = fresh(library).detect(frames["chapter_title1"], PKG)
    assert s.state is State.CHAPTER_TITLE
    assert "chapter_title_label" in s.matches


@have_frames
def test_skin_reward_frame_is_skin_reward_with_the_button_match(library, frames):
    s = fresh(library).detect(frames["skin_reward1"], PKG)
    assert s.state is State.SKIN_REWARD
    btn = s.matches["skin_reward_button"]
    # the template is the word without "(1)", so its centre sits left of the button centre
    # (800,805) but well inside the button (x 680-920, y 768-845)
    assert 700 <= btn.x <= 900 and abs(btn.y - 805) <= 20, btn


@have_frames
def test_gear_banner_is_boss_prompt_at_once(library, frames):
    s = fresh(library).detect(frames["gear_banner1"], PKG)
    assert s.state is State.BOSS_PROMPT
    m = s.matches[DIM_ROW]
    assert 1150 <= m.x <= 1400 and abs(m.y - 620) <= 20, m


@have_frames
def test_gear_banner_boss_prompt_taps_the_matched_row_in_quest_mode(library, frames):
    s = fresh(library).detect(frames["gear_banner1"], PKG)
    p, cfg, _ = make("quest")
    a = p.decide(s)
    m = s.matches[DIM_ROW]
    assert taps(a) == [(m.x, m.y)]


@have_frames
def test_other_screens_do_not_become_the_new_states(library, frames):
    # newacct_chapter1_field1: the card over the live field, found by the D36 word variant
    new = {"chapter_title1": State.CHAPTER_TITLE, "skin_reward1": State.SKIN_REWARD,
           "newacct_chapter1_field1": State.CHAPTER_TITLE}
    for name, img in frames.items():
        st = fresh(library).detect(img, PKG).state
        if name in new:
            assert st is new[name], name
        else:
            assert st not in (State.CHAPTER_TITLE, State.SKIN_REWARD), name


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


LOWER = {"cutscene_skip", "tap_to_continue_text", "menu_back_arrow", "event_popup_close",
         "quick_use_title", "map_globe", "guide_boss_text", "hud_caret", "quest_follow_button",
         "boss_challenge_row", "boss_page_def_label", "dungeon_page_title", "login_icons",
         "char_select_header", "announcement_title", "auto_mode_title"}


@pytest.mark.parametrize("new,state", [("chapter_title_label", State.CHAPTER_TITLE),
                                       ("skin_reward_title", State.SKIN_REWARD)])
def test_new_states_outrank_cutscene_menu_and_guide_entries(new, state):
    assert detect({new, *LOWER}, guide=True).state is state


@pytest.mark.parametrize("new", ["chapter_title_label", "skin_reward_title"])
@pytest.mark.parametrize("top,state", [
    ("revive_title", State.DEAD), ("faction_choice", State.CHOICE_REQUIRED),
    ("quit_confirm_text", State.QUIT_CONFIRM), ("load_fail_text", State.LOAD_FAILED),
    ("equip_offer_button", State.EQUIP_OFFER),
])
def test_new_states_sit_below_the_dead_choice_quit_load_equip_states(new, top, state):
    assert detect({new, top}).state is state


def test_skin_reward_collects_its_button_match():
    s = detect({"skin_reward_title", "skin_reward_button"})
    assert s.state is State.SKIN_REWARD and "skin_reward_button" in s.matches
    assert "skin_reward_button" not in detect({"skin_reward_title"}).matches


def test_dim_boss_row_decides_boss_prompt_and_sits_with_the_strict_row():
    assert detect({DIM_ROW}).state is State.BOSS_PROMPT
    names = [n for n, _ in PRIORITY]
    assert abs(names.index(DIM_ROW) - names.index("boss_challenge_row")) == 1
    assert detect({DIM_ROW, "event_popup_close", "cutscene_skip"}).state is State.BOSS_PROMPT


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


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def halted(actions):
    return any(isinstance(a, Halt) for a in actions)


def captured(actions, reason):
    return any(isinstance(a, Capture) and a.reason == reason for a in actions)


def chapter():
    return Snapshot(State.CHAPTER_TITLE, matches={"chapter_title_label": Match(800, 125, 0.9)})


def skin(btn=(767, 808)):
    m = {"skin_reward_title": Match(1150, 245, 0.9)}
    if btn:
        m["skin_reward_button"] = Match(*btn, 0.95)
    return Snapshot(State.SKIN_REWARD, matches=m)


@pytest.mark.parametrize("mode", ["quest", "level", "monster"])
def test_chapter_title_waits_without_any_press(mode):
    p, _, clock = make(mode)
    for t in (0, 1, 5, 10, 29):
        clock.t = t
        a = p.decide(chapter())
        assert not any(isinstance(x, (Tap, Back, StopApp, StartApp, Halt, Capture)) for x in a)


def test_chapter_title_halts_after_max_with_an_injected_clock():
    p, _, clock = make(chapter_title_max_s=30.0)
    p.decide(chapter())
    clock.t = 30.0
    assert not halted(p.decide(chapter()))
    clock.t = 30.5
    a = p.decide(chapter())
    assert halted(a) and captured(a, "chapter_title_stuck") and not taps(a)


def test_chapter_title_timer_restarts_for_each_card():
    p, _, clock = make(chapter_title_max_s=30.0)
    p.decide(chapter())
    clock.t = 20
    p.decide(Snapshot(State.FARMING))
    clock.t = 40
    p.decide(chapter())
    clock.t = 60
    assert not halted(p.decide(chapter()))
    clock.t = 71
    assert halted(p.decide(chapter()))


def test_chapter_title_is_not_unknown_and_does_not_start_the_unknown_timer():
    p, _, clock = make(on_unknown="halt", unknown_halt_s=8.0, cutscene_unknown_halt_s=8.0,
                       chapter_title_max_s=300.0)
    for t in range(0, 20, 2):
        clock.t = t
        a = p.decide(chapter())
        assert not captured(a, "unknown") and not halted(a)
    # an UNKNOWN right after starts its own timer from zero
    clock.t = 20
    assert captured(p.decide(Snapshot(State.UNKNOWN)), "unknown")
    clock.t = 25
    assert not halted(p.decide(Snapshot(State.UNKNOWN)))
    clock.t = 28.5
    assert halted(p.decide(Snapshot(State.UNKNOWN)))


def test_skin_reward_taps_the_matched_button_only():
    p, _, _ = make()
    a = p.decide(skin((767, 808)))
    assert taps(a) == [(767, 808)]
    assert [x.label for x in a if isinstance(x, Tap)] == ["skin_reward_confirm"]
    assert [x.seconds for x in a if isinstance(x, Wait)] == [2.0]
    assert not any(isinstance(x, Back) for x in a)


@pytest.mark.parametrize("mode", ["quest", "level", "monster"])
def test_skin_reward_taps_in_every_mode(mode):
    assert taps(make(mode)[0].decide(skin((760, 800)))) == [(760, 800)]


def test_skin_reward_without_a_button_match_never_taps():
    p, _, clock = make()
    for t in range(5):
        clock.t = t
        a = p.decide(skin(btn=None))
        assert not taps(a) and not any(isinstance(x, (Back, StopApp, StartApp)) for x in a)


def test_skin_reward_loop_guard_halts_after_max_taps_in_window():
    p, _, clock = make(skin_reward_max_taps=4, skin_reward_window_s=60.0)
    for i in range(4):
        clock.t = i * 3
        assert taps(p.decide(skin()))
    clock.t = 12
    a = p.decide(skin())
    assert halted(a) and captured(a, "skin_reward_stuck") and not taps(a)


def test_skin_reward_taps_age_out_of_the_window():
    p, _, clock = make(skin_reward_max_taps=2, skin_reward_window_s=60.0)
    for t in (0, 10, 100):
        clock.t = t
        a = p.decide(skin())
        assert taps(a) and not halted(a)


def test_skin_reward_is_not_unknown():
    p, _, clock = make(on_unknown="halt", unknown_halt_s=8.0, skin_reward_max_taps=99)
    for t in range(0, 20, 3):
        clock.t = t
        a = p.decide(skin())
        assert not captured(a, "unknown") and not halted(a)


# ---- config ------------------------------------------------------------------------------------

MINIMAL = """
    ldplayer_path: 'D:\\LDPlayer\\LDPlayer9'
    mode: quest
"""


def write(tmp_path, text):
    p = tmp_path / "bot.yaml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_new_screen_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert cfg.chapter_title_max_s == 30.0
    assert (cfg.skin_reward_max_taps, cfg.skin_reward_window_s) == (4, 60.0)


@pytest.mark.parametrize("key,bad", [
    ("chapter_title_max_s", "0"), ("chapter_title_max_s", "-1"), ("chapter_title_max_s", "x"),
    ("skin_reward_max_taps", "0"), ("skin_reward_max_taps", "2.5"),
    ("skin_reward_max_taps", "'4'"), ("skin_reward_max_taps", "true"),
    ("skin_reward_window_s", "0"), ("skin_reward_window_s", "-5"), ("skin_reward_window_s", "x"),
])
def test_new_screen_keys_validated(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write(tmp_path, MINIMAL + f"    {key}: {bad}\n"))


def test_new_screen_keys_accept_valid_values(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL + "    chapter_title_max_s: 12\n"
                                                "    skin_reward_max_taps: 1\n"
                                                "    skin_reward_window_s: 5\n"))
    assert (cfg.chapter_title_max_s, cfg.skin_reward_max_taps, cfg.skin_reward_window_s) == (
        12.0, 1, 5.0)


def test_skin_reward_without_a_button_match_halts_after_the_grace_period_instead_of_hanging():
    p, _, clock = make(skin_reward_window_s=60.0)
    clock.t = 0
    assert not halted(p.decide(skin(btn=None)))
    clock.t = 50
    assert not halted(p.decide(skin(btn=None)))
    clock.t = 61
    a = p.decide(skin(btn=None))
    assert halted(a) and captured(a, "skin_reward_no_button")
    assert not taps(a)  # even when giving up, never a guessed tap


def test_skin_reward_grace_timer_restarts_for_a_new_episode():
    p, _, clock = make(skin_reward_window_s=60.0)
    clock.t = 0
    p.decide(skin(btn=None))
    clock.t = 30
    p.decide(Snapshot(State.FARMING))
    clock.t = 100  # a new reward screen much later is not 100 s old
    assert not halted(p.decide(skin(btn=None)))


def test_skin_reward_tapping_normally_never_trips_the_missing_button_grace():
    p, _, clock = make(skin_reward_window_s=60.0, skin_reward_max_taps=9)
    for t in (0, 10, 20, 30, 40, 50, 70):
        clock.t = t
        assert not halted(p.decide(skin()))
