"""D59 P1: the Qi-guide box and the other player's plan page are left safely, from matched buttons."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Capture, Halt, Snapshot, State, Tap
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FR = ROOT / "tests" / "frames"
PKG = "com.efun.aerxjhw.sea.ld"


def pol():
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest"), lambda: 0.0)


def taps(a):
    return [(x.x, x.y, x.label) for x in a if isinstance(x, Tap)]


def test_dialog_presses_its_cancel():
    s = Snapshot(State.QI_GUIDE_DIALOG, matches={"qi_guide_cancel": Match(650, 620, 0.9)})
    assert taps(pol().decide(s)) == [(650, 620, "qi_guide_cancel")]


def test_view_leaves_with_the_matched_back_arrow():
    s = Snapshot(State.QI_GUIDE_VIEW, matches={"menu_back_arrow": Match(45, 45, 0.9)})
    assert taps(pol().decide(s)) == [(45, 45, "qi_guide_view_back")]


@pytest.mark.parametrize("state", [State.QI_GUIDE_DIALOG, State.QI_GUIDE_VIEW])
def test_no_button_captures_and_halts_without_tapping(state):
    a = pol().decide(Snapshot(state, matches={}))
    assert any(isinstance(x, Halt) for x in a) and any(isinstance(x, Capture) for x in a) and not taps(a)


def test_repeated_presses_give_up():
    p = pol()
    s = Snapshot(State.QI_GUIDE_DIALOG, matches={"qi_guide_cancel": Match(650, 620, 0.9)})
    out = [p.decide(s) for _ in range(5)]
    assert any(isinstance(x, Halt) for x in out[-1])


def _state(name):
    f = FR / f"{name}.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    img = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(img, PKG)


@pytest.mark.parametrize("name", ["th_qi_guide_dialog1", "th_qi_guide_dialog2",
                                  "th_qi_guide_dialog_r1", "th_qi_guide_dialog_r3"])
def test_real_dialog_frames(name):
    s = _state(name)
    assert s.state is State.QI_GUIDE_DIALOG and "qi_guide_cancel" in s.matches
    assert abs(s.matches["qi_guide_cancel"].x - 653) <= 8


@pytest.mark.parametrize("name", ["th_qi_guide_view1", "th_qi_guide_view2"])
def test_real_view_frames(name):
    s = _state(name)
    assert s.state is State.QI_GUIDE_VIEW and abs(s.matches["menu_back_arrow"].x - 45) <= 12


@pytest.mark.parametrize("name", ["th_qi_page_healer1", "th_qi_page1", "th_qi_page2", "th_skills_class_row1"])
def test_own_pages_are_not_the_guide_screens(name):
    assert _state(name).state not in (State.QI_GUIDE_DIALOG, State.QI_GUIDE_VIEW)
