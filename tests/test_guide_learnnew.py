"""The bubble "รีบไปเรียนรู้วิชายุทธ์ใหม่สิ!" (new character, Lv.3-4; seen 2026-12-10/11 on fresh4/fresh5):
it names the "เพิ่มเติม" menu like "เรามาเรียนรู้วิชาตัวเบากันเถอะ" does, so the bot presses it instead of halting."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.policy import Policy
from bot.states.types import Halt, Snapshot, State, Tap
from bot.vision.guide import find_guide_bubble
from bot.vision.guide_text import GuideTextLibrary
from bot.vision.templates import Match

ROOT = Path(__file__).resolve().parent.parent


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_real_bubble_is_classified_as_learnnew():
    f = ROOT / "tests" / "frames" / "th_guide_learnnew1.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    img = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
    m = find_guide_bubble(img)
    assert m is not None
    hit = GuideTextLibrary().classify(img, m)
    assert hit is not None and hit[0] == "learnnew"


def test_learnnew_presses_the_more_button():
    p = Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest"), Clock())
    s = Snapshot(State.GUIDE_HINT, matches={"guide_text:learnnew": Match(1300, 335, 0.8)})
    out = p.decide(s)
    assert [(a.x, a.y) for a in out if isinstance(a, Tap)] == [p._cfg.point("more_button")]
    assert not any(isinstance(a, Halt) for a in out)


def test_skills_bubble_on_an_unverified_class_halts_instead_of_looping():
    p = Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest"), Clock())
    p.char_class = "mage"   # read from the game; skills are verified for the seven current classes only (a new class starts gated)
    s = Snapshot(State.GUIDE_HINT, matches={"guide_text:skills": Match(1300, 335, 0.8)})
    out = p.decide(s)
    assert any(isinstance(a, Halt) for a in out) and not any(isinstance(a, Tap) for a in out)


def test_skills_bubble_on_healer_or_unread_class_still_presses():
    for cls in ("healer", None):
        p = Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest"), Clock())
        p.char_class = cls
        s = Snapshot(State.GUIDE_HINT, matches={"guide_text:skills": Match(1300, 335, 0.8)})
        out = p.decide(s)
        assert [(a.x, a.y) for a in out if isinstance(a, Tap)] == [p._cfg.point("skills_button")]
