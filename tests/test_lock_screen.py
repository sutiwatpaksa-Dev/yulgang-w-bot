"""The game's own lock screen ("Drag Lock icon to unlock", docs/box-lock-screen.md): found by the blue
key, left by dragging that key up; tapping does not wake it. A loop of wake <-> lock must end in a halt."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Capture, Halt, Snapshot, State, Swipe, Tap, Wait
from bot.vision.lock_icon import find_lock_icon
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
PKG = "com.efun.aerxjhw.sea.ld"
KEY = Match(799, 495, 1.0, 30, 40)


def lock_frame(blobs=((786, 474, 26, 34),), bg=5):
    f = np.full((900, 1600, 3), bg, np.uint8)
    for x, y, w, h in blobs:
        f[y:y + h, x:x + w] = (230, 80, 20)  # BGR: saturated blue, like the key
    return f


def test_finds_the_key_at_its_centre():
    m = find_lock_icon(lock_frame())
    assert m is not None and abs(m.x - 799) <= 3 and abs(m.y - 491) <= 5


def test_finds_the_key_on_a_scaled_frame():
    f = cv2.resize(lock_frame(), (800, 450))
    m = find_lock_icon(f)
    assert m is not None and abs(m.x - 799) <= 4


def test_no_key_on_a_plain_frame():
    assert find_lock_icon(lock_frame(blobs=())) is None


def test_a_big_blue_area_is_not_the_key():  # sky / water / gems
    assert find_lock_icon(lock_frame(blobs=((700, 420, 200, 150),))) is None


def test_two_blue_blobs_are_not_the_key():
    assert find_lock_icon(lock_frame(blobs=((786, 474, 26, 34), (850, 520, 26, 34)))) is None


def test_a_blue_blob_outside_the_zone_is_not_the_key():
    assert find_lock_icon(lock_frame(blobs=((100, 100, 30, 40),))) is None


def test_detector_calls_it_lock_screen_first():
    d = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG)
    snap = d.detect(lock_frame(), PKG)
    assert snap.state is State.LOCK_SCREEN and "lock_icon" in snap.matches


@pytest.mark.parametrize("name", ["phone_lock_box41"])
def test_real_lock_frame(name):
    f = ROOT / "tests" / "frames_phone" / f"{name}.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    m = find_lock_icon(cv2.imdecode(np.fromfile(str(f), np.uint8), 1))
    assert m is not None and abs(m.x - 799) <= 5 and abs(m.y - 495) <= 5


# ---- policy ---------------------------------------------------------------------

class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def pol(mode="quest"):
    c = Clock()
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode=mode), c), c


def lock():
    return Snapshot(State.LOCK_SCREEN, matches={"lock_icon": KEY})


def test_quest_drags_the_found_key_up_then_waits():
    p, _ = pol()
    out = p.decide(lock())
    sw = [a for a in out if isinstance(a, Swipe)]
    assert len(sw) == 1 and (sw[0].x1, sw[0].y1, sw[0].x2) == (799, 495, 799)
    assert 150 <= sw[0].y1 - sw[0].y2 <= 250 and sw[0].duration_ms >= 400
    assert any(isinstance(a, Wait) for a in out)


@pytest.mark.parametrize("mode", ["level", "monster"])
def test_farm_modes_do_not_touch_the_lock_screen(mode):
    p, _ = pol(mode)
    assert p.decide(lock()) == []


def test_never_swipes_while_a_dungeon_window_is_active():
    p, c = pol()
    p.decide(Snapshot(State.IN_DUNGEON))
    assert p.decide(lock()) == []


def test_the_fourth_drag_without_a_healthy_screen_halts():
    p, _ = pol()
    for _ in range(3):
        assert any(isinstance(a, Swipe) for a in p.decide(lock()))
        p.decide(Snapshot(State.AUTO_MODE))  # wake -> lock -> wake ... (the loop of 2026-12-08)
    out = p.decide(lock())
    assert any(isinstance(a, Halt) for a in out) and any(isinstance(a, Capture) for a in out)
    assert not any(isinstance(a, Swipe) for a in out)


def test_farming_ends_the_streak():
    p, _ = pol()
    for _ in range(3):
        p.decide(lock())
        p.decide(Snapshot(State.AUTO_MODE))
    p.decide(Snapshot(State.FARMING))
    assert any(isinstance(a, Swipe) for a in p.decide(lock()))


def test_after_a_drag_the_next_continuous_mode_is_left_by_the_exit_tap_not_the_wake_tap():
    p, c = pol()
    p.decide(lock())
    c.t += 4
    out = p.decide(Snapshot(State.AUTO_MODE))
    taps = [a for a in out if isinstance(a, Tap)]
    assert len(taps) == 1 and (taps[0].x, taps[0].y) == (200, 235) and taps[0].label == "unlock_leave"


def test_a_much_later_continuous_mode_is_woken_the_usual_way():
    p, c = pol()
    p.decide(lock())
    c.t += 600
    out = p.decide(Snapshot(State.AUTO_MODE))
    assert [a.label for a in out if isinstance(a, Tap)] == ["wake_tap"]
