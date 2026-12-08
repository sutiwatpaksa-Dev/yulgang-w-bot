"""A1 (2026-12-06): the quest-panel tap goes to the highlighted (tracked) row, not a fixed point."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Snapshot, State, Tap
from bot.vision.quest_rows import tracked_row_y
from bot.vision.templates import TemplateLibrary

ROOT = Path(__file__).resolve().parents[1]
PKG = "com.efun.aerxjhw.sea.ld"


def frame_of(name):
    p = ROOT / "tests" / "frames" / f"{name}.png"
    if not p.exists():
        pytest.skip(f"frame {name} missing")
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("name,expected", [
    ("th_quest_tracked_row_bounty1", 430),   # 4th row highlighted (the stall row is the 2nd)
    ("th_stall_quest1", 430),
    ("th_quest_gem_row1", 234),              # first row highlighted
    ("th_quest_checks1", 234),
])
def test_tracked_row_center(name, expected):
    y = tracked_row_y(frame_of(name))
    assert y is not None and abs(y - expected) <= 6


def test_none_without_panel():
    assert tracked_row_y(np.zeros((900, 1600, 3), np.uint8)) is None


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def _policy():
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="quest")
    return Policy(cfg, Clock()), cfg


def test_detector_puts_row_in_snapshot_and_policy_taps_it():
    det = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG)
    snap = det.detect(frame_of("th_quest_tracked_row_bounty1"), PKG)
    assert snap.state == State.FARMING and snap.quest_row_y is not None
    pol, cfg = _policy()
    taps = [a for a in pol.decide(snap) if isinstance(a, Tap) and a.label == "quest_panel"]
    assert taps and abs(taps[0].y - 430) <= 6 and taps[0].x == cfg.point("quest_panel")[0]


def test_fallback_to_fixed_point_when_no_row():
    pol, cfg = _policy()
    taps = [a for a in pol.decide(Snapshot(State.FARMING, app=PKG)) if isinstance(a, Tap)]
    assert [(t.x, t.y) for t in taps] == [tuple(cfg.point("quest_panel"))]


def test_equip_guide_bubble_taps_the_equipment_icon():
    """2026-12-08: the "แตะเปิดหน้าอุปกรณ์" tutorial bubble (quest 'ตีบวกอุปกรณ์') halted fresh4."""
    det = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG)
    snap = det.detect(frame_of("th_guide_equip1"), PKG)
    assert snap.state == State.GUIDE_HINT and "guide_equip_text" in snap.matches
    pol, cfg = _policy()
    taps = [a for a in pol.decide(snap) if isinstance(a, Tap)]
    assert [(t.x, t.y, t.label) for t in taps] == [(1553, 668, "equip_button")]
