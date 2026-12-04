"""Skills page (new account "learn the light-body skill" quest): follow the game's red dots.

Order the user showed (2026-12-02): support tab (red dot) -> skill slot (red dot) -> "ฝึกปรือ" ->
Back. Every tap is placed relative to a dot / template that was matched in this very frame.
"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Halt, Snapshot, State, Tap
from bot.vision.reddot import classify_skill_dots, find_red_dots
from bot.vision.templates import Match

FRAMES = Path(__file__).resolve().parent / "frames"
have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(mode="quest", **kw):
    clock = Clock()
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, **kw)
    return Policy(cfg, clock), cfg, clock


def page(**matches):
    return Snapshot(State.SKILLS_PAGE, matches=matches)


TAB_DOT, SLOT_DOT = Match(475, 181, 0.78, 21, 21), Match(599, 256, 0.78, 22, 21)
TRAIN = Match(1312, 828, 0.95, 200, 60)


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def test_tab_dot_first_and_the_tap_is_placed_from_the_dot():
    p, _, _ = make()
    a = p.decide(page(red_dot_tab=TAB_DOT, red_dot_slot=SLOT_DOT, skill_train_button=TRAIN))
    assert taps(a) == [(TAB_DOT.x - 60, TAB_DOT.y + 21)]


def test_then_the_slot_dot_then_the_train_button_then_back():
    p, _, _ = make()
    assert taps(p.decide(page(red_dot_slot=SLOT_DOT, skill_train_button=TRAIN))) == [
        (SLOT_DOT.x - 44, SLOT_DOT.y + 44)]
    assert taps(p.decide(page(skill_train_button=TRAIN))) == [(TRAIN.x, TRAIN.y)]
    a = p.decide(page())
    assert any(isinstance(x, Back) for x in a) and not taps(a)


def test_a_dot_that_stays_after_the_tap_does_not_starve_the_later_steps():
    # real run (fresh2): the tab keeps its red dot after it is pressed; the bot pressed it 12x
    p, _, _ = make()
    everything = dict(red_dot_tab=TAB_DOT, red_dot_slot=SLOT_DOT, skill_train_button=TRAIN)
    seen = []
    for _ in range(8):
        a = p.decide(page(**everything))
        seen.append(taps(a)[0] if taps(a) else "back")
    tab, slot = (TAB_DOT.x - 60, TAB_DOT.y + 21), (SLOT_DOT.x - 44, SLOT_DOT.y + 44)
    assert seen[:6] == [tab, tab, slot, slot, (TRAIN.x, TRAIN.y), (TRAIN.x, TRAIN.y)]
    assert seen[6] == "back"


def test_going_in_and_out_of_the_page_without_progress_halts_with_a_picture():
    p, _, clock = make()
    halted = False
    for i in range(200):
        clock.t = i * 5
        a = p.decide(page(red_dot_tab=TAB_DOT))
        if any(isinstance(x, Halt) for x in a):
            halted = True
            assert any(isinstance(x, Capture) for x in a) and not taps(a)
            break
        p.decide(Snapshot(State.FARMING))  # leaves the page: per-visit counts start over
    assert halted


def test_other_modes_just_close_the_page():
    p, _, _ = make(mode="level")
    a = p.decide(page(red_dot_tab=TAB_DOT))
    assert any(isinstance(x, Back) for x in a) and not taps(a)


def test_classify_keeps_only_the_tab_dot_and_the_list_dot():
    left_tab = Match(179, 102, 0.8, 21, 21)       # "วรยุทธ์" side tab: not ours
    hud = Match(1574, 315, 0.8, 21, 21)           # HUD badge: not ours
    out = classify_skill_dots([left_tab, TAB_DOT, SLOT_DOT, hud])
    assert out == {"red_dot_tab": TAB_DOT, "red_dot_slot": SLOT_DOT}
    assert classify_skill_dots([left_tab, hud]) == {}


@have_frames
@pytest.mark.parametrize("name,tab_dot", [("newacct_skills_page2", (475, 181)),
                                          ("newacct_skills_page3", (341, 181))])
def test_the_skills_page_wins_over_its_own_guide_bubble_and_gets_its_dots(name, tab_dot):
    # both frames carry a pink bubble ("เลือกซัพพอร์ต" / "เลือกวิชายุทธ์ที่เรียนรู้ได้"); the dot
    # script handles the whole page, so the page must not be reported as an unknown GUIDE_HINT
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    lib = TemplateLibrary(Path(__file__).resolve().parent.parent / "assets" / "templates")
    img = cv2.imdecode(np.fromfile(str(FRAMES / f"{name}.png"), np.uint8), 1)
    s = Detector(lib, "com.efun.aerxjhw.sea.ld").detect(img, "com.efun.aerxjhw.sea.ld")
    assert s.state is State.SKILLS_PAGE
    assert abs(s.matches["red_dot_tab"].x - tab_dot[0]) <= 3
    assert "red_dot_slot" in s.matches and "skill_train_button" in s.matches


@have_frames
def test_real_skills_page_has_exactly_the_three_dots():
    img = cv2.imdecode(np.fromfile(str(FRAMES / "newacct_skills_page2.png"), np.uint8), 1)
    dots = [(m.x, m.y) for m in find_red_dots(img)]
    assert len(dots) == 3
    for ex, ey in [(179, 102), (475, 181), (599, 256)]:
        assert any(abs(x - ex) <= 3 and abs(y - ey) <= 3 for x, y in dots), (ex, ey, dots)
    assert set(classify_skill_dots(find_red_dots(img))) == {"red_dot_tab", "red_dot_slot"}


# ---- both tabs carry a dot: the quest wants the support tab (user, 2026-12-04) ------------------

LEFT_TAB_DOT = Match(341, 181, 0.78, 21, 21)


def test_classify_keeps_a_second_tab_dot_when_both_tabs_have_one():
    out = classify_skill_dots([LEFT_TAB_DOT, TAB_DOT, SLOT_DOT])
    assert out == {"red_dot_tab": LEFT_TAB_DOT, "red_dot_tab_2": TAB_DOT, "red_dot_slot": SLOT_DOT}


def test_support_tab_is_pressed_first_and_the_selected_tab_is_left_alone():
    p, _, _ = make()
    both = dict(red_dot_tab=LEFT_TAB_DOT, red_dot_tab_2=TAB_DOT, red_dot_slot=SLOT_DOT,
                skill_train_button=TRAIN)
    pressed = [taps(p.decide(page(**both)))[0] for _ in range(6)]
    # support tab (dot - 60, +21) twice, then the slot twice, then train twice; never the left tab
    assert pressed[:2] == [(415, 202)] * 2
    assert pressed[2:4] == [(SLOT_DOT.x - 44, SLOT_DOT.y + 44)] * 2
    assert pressed[4:] == [(TRAIN.x, TRAIN.y)] * 2
    assert not any(isinstance(x, Tap) and (x.x, x.y) == (281, 202) for x in p.decide(page(**both)))


@have_frames
def test_real_skills_page_with_both_tab_dots():
    path = FRAMES / "th_skills_both_dots1.png"
    if not path.exists():
        pytest.skip("real frame missing")
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), 1)
    out = classify_skill_dots(find_red_dots(img))
    assert abs(out["red_dot_tab"].x - 341) <= 3 and abs(out["red_dot_tab_2"].x - 475) <= 3
