"""D58: the "ตัวละคร" page: detected, class read, left with Back; the bot opens it once per run."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Halt, Snapshot, State, Tap
from bot.vision.templates import TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
PKG = "com.efun.aerxjhw.sea.ld"
CASES = {"sword": "th_char_page_sword", "ninja": "th_char_page_ninja", "spear": "th_char_page_spear",
         "saber": "th_char_page_saber", "harp": "th_char_page_harp", "healer": "th_char_page1", "archer": "th_char_page_archer"}


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def pol(**kw):
    c = Clock()
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw), c), c


def _snap(name):
    f = ROOT / "tests" / "frames" / f"{name}.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    img = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(img, PKG)


@pytest.mark.parametrize("cls,name", CASES.items())
def test_real_char_page_state_and_class(cls, name):
    s = _snap(name)
    assert s.state is State.CHAR_PAGE
    assert s.char_class == cls


@pytest.mark.parametrize("name", ["th_skills_class_row1", "th_qi_page1", "th_reputation1", "th_mail_page1", "th_char_create1"])
def test_other_menus_are_not_char_page(name):
    assert _snap(name).state is not State.CHAR_PAGE


def test_char_page_reads_class_then_backs_out():
    p, c = pol()
    out = p.decide(Snapshot(State.CHAR_PAGE, char_class="ninja"))
    assert p.char_class == "ninja"
    assert any(isinstance(a, Back) for a in out)


def test_unreadable_class_stays_none():
    p, c = pol()
    p.decide(Snapshot(State.CHAR_PAGE, char_class=None))
    assert p.char_class is None


def test_page_that_will_not_close_halts():
    p, c = pol()
    outs = [p.decide(Snapshot(State.CHAR_PAGE)) for _ in range(7)]
    assert any(isinstance(a, Halt) for a in outs[-1])


def _farm(p, c, t):
    c.t = t
    return p.decide(Snapshot(State.FARMING))


def test_farming_opens_page_once_after_settling():
    p, c = pol()
    assert not any(isinstance(a, Tap) and a.label == "char_page_more" for a in _farm(p, c, 0))
    out = _farm(p, c, 30)
    labels = [a.label for a in out if isinstance(a, Tap)]
    assert labels[:2] == ["char_page_more", "char_page_icon"]


def test_known_class_is_not_opened_again():
    p, c = pol()
    p.decide(Snapshot(State.CHAR_PAGE, char_class="sword"))
    out = _farm(p, c, 100)
    assert not any(isinstance(a, Tap) and str(a.label).startswith("char_page") for a in out)


def test_gives_up_after_five_tries_without_halt():
    p, c = pol()
    seen = 0
    for i in range(10):
        out = _farm(p, c, 30 + i * 60)
        seen += any(isinstance(a, Tap) and a.label == "char_page_icon" for a in out)
        assert not any(isinstance(a, Halt) for a in out)
    assert seen == 5  # every try taps the icon (try 2 alone, the others after "เพิ่มเติม")


def test_read_class_off_in_config():
    p, c = pol(read_char_class=False)
    out = _farm(p, c, 100)
    assert not any(isinstance(a, Tap) and str(a.label).startswith("char_page") for a in out)


from bot.classes import task_allowed_for_class  # noqa: E402


def test_class_gate_table():
    assert task_allowed_for_class("skills", "healer")
    assert not task_allowed_for_class("skills", "sword")
    assert not task_allowed_for_class("qi_upgrade", "ninja")
    assert task_allowed_for_class("skills", None)          # unread: old behaviour
    assert task_allowed_for_class("enhance", "sword")      # not class-dependent


def test_policy_skips_skills_for_unverified_class():
    p, c = pol()
    assert p._task_on("skills")
    p.decide(Snapshot(State.CHAR_PAGE, char_class="sword"))
    assert not p._task_on("skills")
    assert p.class_gated["skills"] == 1
    assert p._task_on("side_quests")


def test_policy_keeps_skills_for_healer():
    p, c = pol()
    p.decide(Snapshot(State.CHAR_PAGE, char_class="healer"))
    assert p._task_on("skills")


def test_guide_fallback_never_opens_the_page():
    p, c = pol()
    for t in (0, 30, 100):
        c.t = t
        out = p.decide(Snapshot(State.GUIDE_HINT))
        assert not any(isinstance(a, Tap) and str(a.label).startswith("char_page") for a in out)
