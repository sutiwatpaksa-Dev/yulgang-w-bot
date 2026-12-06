"""Thai character-creation pages (2026-12-06 real frames): detected, and each page's button is pressed."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import State, Tap
from bot.vision.templates import TemplateLibrary

ROOT = Path(__file__).resolve().parents[1]
PKG = "com.efun.aerxjhw.sea.ld"
CASES = [("th_char_create1", State.CHAR_CREATE, (1395, 818)),
         ("th_char_customize1", State.CHAR_CUSTOMIZE, (1366, 814)),
         ("th_char_name1", State.CHAR_NAME, (942, 618))]


def snap_of(name):
    p = ROOT / "tests" / "frames" / f"{name}.png"
    if not p.exists():
        pytest.skip(f"frame {name} missing")
    frame = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(frame, PKG)


@pytest.mark.parametrize("name,state,xy", CASES)
def test_state_and_button_are_pressed(name, state, xy):
    snap = snap_of(name)
    assert snap.state == state
    class Clock:
        def __call__(self):
            return 1000.0
    pol = Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest"), Clock())
    taps = [a for a in pol.decide(snap) if isinstance(a, Tap)]
    assert len(taps) == 1 and abs(taps[0].x - xy[0]) <= 40 and abs(taps[0].y - xy[1]) <= 25
