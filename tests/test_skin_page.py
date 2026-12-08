"""The "สกิน" wardrobe page (a skin item's "ใช้") is left with Back; a fly-over after loading is waited out."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Halt, Snapshot, State
from bot.vision.templates import TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
PKG = "com.efun.aerxjhw.sea.ld"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def pol():
    c = Clock()
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="level"), c), c


def test_skin_page_presses_back_then_gives_up():
    p, _ = pol()
    outs = [p.decide(Snapshot(State.SKIN_PAGE)) for _ in range(6)]
    assert all(any(isinstance(x, Back) for x in o) for o in outs[:4])
    assert any(isinstance(x, Halt) for x in outs[-1]) and any(isinstance(x, Capture) for x in outs[-1])


def test_unknown_after_loading_is_waited_like_a_cutscene():
    p, c = pol()
    c.t = 0
    p.decide(Snapshot(State.LOADING))
    c.t = 1
    p.decide(Snapshot(State.UNKNOWN))
    c.t = 20                      # > unknown_halt_s (8) but < cutscene_unknown_halt_s (60)
    assert not any(isinstance(x, Halt) for x in p.decide(Snapshot(State.UNKNOWN)))


def _state(name):
    f = ROOT / "tests" / "frames" / f"{name}.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    img = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(img, PKG).state


@pytest.mark.parametrize("name", ["th_skin_page1", "th_skin_page2"])
def test_real_skin_page(name):
    assert _state(name) is State.SKIN_PAGE


@pytest.mark.parametrize("name", ["th_qi_page_healer1", "th_hud_bot_icon1", "th_skills_class_row1", "menu1"])
def test_other_pages_are_not_the_skin_page(name):
    assert _state(name) is not State.SKIN_PAGE
