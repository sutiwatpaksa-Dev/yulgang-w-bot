"""The game's "บอท" page (level farming): tap "ไปเดี๋ยวนี้" of the row tagged with the green "แนะนำ".

User's description (2026-12-02): open the HUD "บอท" icon, find the row with the green "แนะนำ" tag
and press its "ไปเดี๋ยวนี้". The green "ไป" (team bot) at the bottom is never pressed. Taps are
placed relative to the tag found in the very frame being looked at.
"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Halt, Snapshot, State, Tap
from bot.vision.greentag import find_recommended_tags
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
FRAME = FRAMES / "levelfarm_botpage1.png"
have_frame = pytest.mark.skipif(not FRAME.is_file(), reason="real frame not present locally")
PKG = "com.efun.aerxjhw.sea.ld"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(mode="level", **kw):
    clock = Clock()
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode=mode, **kw), clock), clock


TAG = Match(1291, 286, 0.8, 58, 33)
CLOSE = Match(1318, 135, 0.9)


def page(**m):
    return Snapshot(State.BOT_PAGE, matches=m)


def taps(a):
    return [(x.x, x.y) for x in a if isinstance(x, Tap)]


@pytest.mark.parametrize("mode", ["level", "quest"])
def test_taps_go_now_of_the_tagged_row_placed_from_the_tag(mode):
    p, _ = make(mode)
    assert taps(p.decide(page(green_tag=TAG, bot_page_close=CLOSE))) == [(TAG.x - 83, TAG.y + 42)]


def test_each_visit_presses_at_most_twice_then_closes_with_the_matched_x():
    p, _ = make()
    s = page(green_tag=TAG, bot_page_close=CLOSE)
    assert len(taps(p.decide(s))) == 1 and len(taps(p.decide(s))) == 1
    third = p.decide(s)
    assert taps(third) == [(CLOSE.x, CLOSE.y)]


def test_no_tag_closes_the_page_and_never_taps_a_remembered_point():
    p, _ = make()
    assert taps(p.decide(page(bot_page_close=CLOSE))) == [(CLOSE.x, CLOSE.y)]
    a = make()[0].decide(page())
    assert any(isinstance(x, Back) for x in a) and not taps(a)


def test_other_modes_only_close_the_page():
    p, _ = make("monster")
    assert taps(p.decide(page(green_tag=TAG, bot_page_close=CLOSE))) == [(CLOSE.x, CLOSE.y)]


def test_a_page_that_keeps_coming_back_halts_with_a_picture():
    p, clock = make()
    halted = False
    for i in range(80):
        clock.t = i * 10
        a = p.decide(page(green_tag=TAG, bot_page_close=CLOSE))
        if any(isinstance(x, Halt) for x in a):
            halted = any(isinstance(x, Capture) for x in a) and not taps(a)
            break
        p.decide(Snapshot(State.FARMING))
    assert halted


@have_frame
def test_real_page_has_exactly_one_recommended_tag_on_the_right():
    img = cv2.imdecode(np.fromfile(str(FRAME), np.uint8), 1)
    tags = find_recommended_tags(img)
    assert len(tags) == 1
    assert abs(tags[0].x - 1291) <= 4 and abs(tags[0].y - 286) <= 4


@have_frame
def test_real_page_is_the_bot_page_not_a_promo_window():
    img = cv2.imdecode(np.fromfile(str(FRAME), np.uint8), 1)
    s = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(img, PKG)
    assert s.state is State.BOT_PAGE
    assert abs(s.matches["green_tag"].x - 1291) <= 4
    assert abs(s.matches["bot_page_close"].x - 1318) <= 8   # the page's own X
