"""Screens of a brand-new account (D36): a story cutscene whose skip button sits on a gold
background (the yellow-mask `cutscene_skip` scores 0.44 there), a chapter card drawn OVER the live
field (the full-screen card's `chapter_title_label` scores 0.00) and a pink guide bubble with an
unmapped text. Each new template has ONE real frame behind it. Skipped without tests/frames."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import PRIORITY, Detector
from bot.states.policy import Policy
from bot.states.types import Capture, Snapshot, State, Tap
from bot.vision.templates import TEMPLATE_SPECS, Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"
PKG = "com.efun.aerxjhw.sea.ld"

have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")

SKIP_B = "cutscene_skip_b"
CHAPTER_B = "chapter_title_word"
# frames that show the "ข้าม >>" button (checked by eye); the white text core is found on all
SKIP_FRAMES = {"newacct_cutscene_elder1", "q1", "q4", "pz1", "now", "now2"}
# frames whose state must not move because of the new cues
IN_FIGHT = {"indungeon1": State.IN_DUNGEON, "indungeon2": State.IN_DUNGEON,
            "indungeon3": State.IN_DUNGEON, "indungeon4": State.IN_DUNGEON,
            "boss_fight1": State.IN_BOSS_FIGHT}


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


def score(library, img, name):
    """Best correlation inside the template's roi, with the threshold switched off."""
    m = library.find(img, name, threshold=-1.0)
    return m.score if m else -1.0


# ---- specs / files -----------------------------------------------------------------------------

@pytest.mark.parametrize("name", [SKIP_B, CHAPTER_B])
def test_new_templates_have_specs_and_files(name):
    assert name in TEMPLATE_SPECS, name
    assert (TEMPLATES / f"{name}.png").is_file(), name


def test_skip_variant_shares_the_roi_of_cutscene_skip_and_chapter_word_is_central():
    assert TEMPLATE_SPECS[SKIP_B].roi == TEMPLATE_SPECS["cutscene_skip"].roi
    x0, y0, x1, y1 = TEMPLATE_SPECS[CHAPTER_B].roi
    assert 500 <= x0 and x1 <= 1100 and y0 >= 250 and y1 <= 450


# ---- score gaps over EVERY local frame (>= 0.2 required) ---------------------------------------

@have_frames
def test_skip_variant_gap_over_all_frames(library, frames):
    spec = TEMPLATE_SPECS[SKIP_B]
    hits = {n: score(library, img, SKIP_B) for n, img in frames.items() if n in SKIP_FRAMES}
    other = {n: score(library, img, SKIP_B) for n, img in frames.items() if n not in SKIP_FRAMES}
    assert "newacct_cutscene_elder1" in hits
    assert min(hits.values()) >= spec.threshold + 0.1, hits
    assert max(other.values()) <= spec.threshold - 0.2, max(other, key=other.get)


@have_frames
def test_chapter_word_gap_over_all_frames(library, frames):
    spec = TEMPLATE_SPECS[CHAPTER_B]
    own = score(library, frames["newacct_chapter1_field1"], CHAPTER_B)
    other = {n: score(library, img, CHAPTER_B) for n, img in frames.items()
             if n != "newacct_chapter1_field1"}
    assert own >= spec.threshold + 0.2, own
    assert max(other.values()) <= spec.threshold - 0.2, max(other, key=other.get)


@have_frames
def test_chapter_word_found_only_in_its_own_frame(library, frames):
    for n, img in frames.items():
        m = library.find(img, CHAPTER_B)
        assert (m is not None) == (n == "newacct_chapter1_field1"), n


@have_frames
@pytest.mark.parametrize("name", sorted(IN_FIGHT))
def test_exit_button_frames_do_not_match_the_skip_variant(library, frames, name):
    assert library.find(frames[name], SKIP_B) is None
    assert library.find(frames[name], "cutscene_skip") is None


# ---- detector on the real frames ---------------------------------------------------------------

@have_frames
def test_elder_cutscene_frame_is_cutscene(library, frames):
    s = fresh(library).detect(frames["newacct_cutscene_elder1"], PKG)
    assert s.state is State.CUTSCENE
    assert SKIP_B in s.matches and "cutscene_skip" not in s.matches


@have_frames
def test_chapter_card_over_the_field_is_chapter_title(library, frames):
    s = fresh(library).detect(frames["newacct_chapter1_field1"], PKG)
    assert s.state is State.CHAPTER_TITLE
    assert CHAPTER_B in s.matches


@have_frames
def test_guide_frame_is_guide_hint_with_unknown_text(library, frames):
    s = fresh(library).detect(frames["newacct_guide1"], PKG)
    assert s.state is State.GUIDE_HINT
    assert not any(t in s.matches for t in ("guide_skills_text", "guide_boss_text"))


@have_frames
@pytest.mark.parametrize("name,state", sorted(IN_FIGHT.items()))
def test_dungeon_and_boss_frames_keep_their_state(library, frames, name, state):
    assert fresh(library).detect(frames[name], PKG).state is state


@have_frames
def test_no_other_frame_becomes_chapter_title_through_the_new_word(library, frames):
    for n, img in frames.items():
        s = fresh(library).detect(img, PKG)
        if n != "newacct_chapter1_field1" and n != "chapter_title1":
            assert s.state is not State.CHAPTER_TITLE, n


# ---- priority (fake library) -------------------------------------------------------------------

class FakeLibrary:
    def __init__(self, present=()):
        self.present = set(present)

    def find(self, frame, name, threshold=None):
        return Match(100, 100, 0.99) if name in self.present else None


BLANK = np.full((900, 1600, 3), (30, 40, 30), np.uint8)


def detect(present):
    det = Detector(FakeLibrary(present), PKG, guide_finder=lambda f: None,
                   exp_reader=lambda f, lib: None)
    return det.detect(BLANK, PKG)


def test_skip_variant_decides_cutscene_at_the_priority_of_cutscene_skip():
    names = [n for n, _ in PRIORITY]
    assert dict(PRIORITY)[SKIP_B] is State.CUTSCENE
    assert abs(names.index(SKIP_B) - names.index("cutscene_skip")) == 1
    assert detect({SKIP_B}).state is State.CUTSCENE
    # same rank: outranked by exactly what outranks cutscene_skip, outranks what it outranks
    assert detect({SKIP_B, "dungeon_timer_label"}).state is State.IN_DUNGEON
    assert detect({SKIP_B, "boss_fight_title"}).state is State.IN_BOSS_FIGHT
    assert detect({SKIP_B, "tap_to_continue_text", "menu_back_arrow"}).state is State.CUTSCENE


def test_chapter_word_decides_chapter_title_at_the_priority_of_the_label():
    names = [n for n, _ in PRIORITY]
    assert dict(PRIORITY)[CHAPTER_B] is State.CHAPTER_TITLE
    assert abs(names.index(CHAPTER_B) - names.index("chapter_title_label")) == 1
    low = {"cutscene_skip", SKIP_B, "menu_back_arrow", "guide_boss_text", "hud_caret"}
    assert detect({CHAPTER_B, *low}).state is State.CHAPTER_TITLE
    assert detect({CHAPTER_B, "revive_title"}).state is State.DEAD


# ---- policy ------------------------------------------------------------------------------------

class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(mode="quest"):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode)
    return Policy(cfg, Clock()), cfg


def test_cutscene_via_the_variant_taps_the_skip_point():
    p, cfg = make()
    a = p.decide(Snapshot(State.CUTSCENE, matches={SKIP_B: Match(1520, 55, 0.99)}))
    assert [(x.x, x.y) for x in a if isinstance(x, Tap)] == [cfg.point("cutscene_skip")]


def test_chapter_title_via_the_word_waits_without_a_tap():
    p, _ = make()
    a = p.decide(Snapshot(State.CHAPTER_TITLE, matches={CHAPTER_B: Match(780, 355, 0.99)}))
    assert not any(isinstance(x, Tap) for x in a)


@have_frames
def test_unknown_guide_bubble_is_never_tapped(library, frames):
    s = fresh(library).detect(frames["newacct_guide1"], PKG)
    p, cfg = make()
    a = p.decide(s)
    bubble = s.matches["guide_bubble"]
    for t in (x for x in a if isinstance(x, Tap)):
        assert abs(t.x - bubble.x) > 5 or abs(t.y - bubble.y) > 5, t
    assert any(isinstance(x, Capture) and x.reason == "guide_unknown" for x in a)
