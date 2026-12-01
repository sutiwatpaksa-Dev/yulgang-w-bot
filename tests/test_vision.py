import cv2
import numpy as np
import pytest

from bot.vision.bars import BARS, read_bar
from bot.vision.frames import frame_changed, normalize_frame
from bot.vision.templates import Match, match_template

REF = (1600, 900)


def blank(w=1600, h=900, color=(30, 40, 30)):
    img = np.empty((h, w, 3), np.uint8)
    img[:] = color
    return img


def make_patch():
    """A feature-rich 60x40 patch that survives mild rescaling."""
    p = np.full((40, 60, 3), (200, 200, 40), np.uint8)
    cv2.rectangle(p, (5, 5), (30, 20), (20, 20, 220), -1)
    cv2.circle(p, (45, 28), 8, (240, 240, 240), -1)
    cv2.line(p, (0, 39), (59, 0), (0, 0, 0), 3)
    return p


def paste(frame, patch, x, y):
    h, w = patch.shape[:2]
    frame[y:y + h, x:x + w] = patch
    return frame


# ---- match_template ------------------------------------------------------

def test_match_returns_center_in_reference_coordinates():
    frame = paste(blank(), make_patch(), 400, 300)
    m = match_template(frame, make_patch())
    assert isinstance(m, Match)
    assert m.score > 0.95
    assert (m.x, m.y) == (430, 320)  # center of the 60x40 patch


def test_match_returns_none_when_absent():
    assert match_template(blank(), make_patch()) is None


def test_match_works_on_a_smaller_screen_and_reports_reference_coordinates():
    frame = paste(blank(), make_patch(), 400, 300)
    small = cv2.resize(frame, (800, 450), interpolation=cv2.INTER_AREA)
    m = match_template(small, make_patch(), threshold=0.8)
    assert m is not None
    assert abs(m.x - 430) <= 3 and abs(m.y - 320) <= 3


def test_match_respects_threshold():
    frame = paste(blank(), make_patch(), 400, 300)
    noisy = frame.copy()
    rng = np.random.default_rng(0)
    noise = rng.integers(-90, 90, noisy.shape)
    noisy = np.clip(noisy.astype(int) + noise, 0, 255).astype(np.uint8)
    assert match_template(noisy, make_patch(), threshold=0.999) is None


def test_template_larger_than_frame_is_none_not_a_crash():
    assert match_template(blank(100, 100), make_patch()) is None


# ---- normalize_frame ---------------------------------------------------------

def test_normalize_resizes_to_reference_and_keeps_reference_size():
    assert normalize_frame(blank(800, 450)).shape == (900, 1600, 3)
    f = blank()
    assert normalize_frame(f) is f


# ---- read_bar ------------------------------------------------------------------

def draw_bar(frame, name, fraction):
    b = BARS[name]
    frame[b.y0:b.y1 + 1, b.x0:b.x1 + 1] = (22, 28, 26)  # empty (dark)
    filled = int(round((b.x1 - b.x0 + 1) * fraction))
    color = (55, 55, 185) if b.channel == "r" else (185, 90, 40)  # BGR
    if filled:
        frame[b.y0:b.y1 + 1, b.x0:b.x0 + filled] = color
    return frame


@pytest.mark.parametrize("name", ["hp", "mp"])
@pytest.mark.parametrize("fraction", [0.0, 0.25, 0.5, 0.93, 1.0])
def test_read_bar_matches_drawn_fraction(name, fraction):
    frame = draw_bar(blank(), name, fraction)
    assert read_bar(frame, name) == pytest.approx(fraction, abs=0.02)


def test_read_bar_ignores_white_text_over_the_bar():
    frame = draw_bar(blank(), "hp", 0.6)
    b = BARS["hp"]
    cx = (b.x0 + b.x1) // 2
    frame[b.y0 + 3:b.y0 + 12, cx - 40:cx + 40] = (240, 240, 240)  # "173/173" text
    assert read_bar(frame, "hp") == pytest.approx(0.6, abs=0.03)


def test_read_bar_on_smaller_screen():
    frame = draw_bar(blank(), "hp", 0.5)
    small = cv2.resize(frame, (800, 450), interpolation=cv2.INTER_AREA)
    assert read_bar(small, "hp") == pytest.approx(0.5, abs=0.03)


def test_read_bar_unknown_name():
    with pytest.raises(KeyError):
        read_bar(blank(), "xp")


# ---- frame_changed -------------------------------------------------------------

def test_identical_frames_not_changed():
    a = blank()
    assert frame_changed(a, a.copy()) is False


def test_tiny_noise_not_changed():
    a = blank()
    rng = np.random.default_rng(1)
    b = np.clip(a.astype(int) + rng.integers(-1, 2, a.shape), 0, 255).astype(np.uint8)
    assert frame_changed(a, b) is False


def test_real_change_detected():
    a = blank()
    b = a.copy()
    b[200:700, 300:1300] = (220, 30, 30)
    assert frame_changed(a, b) is True


def test_frame_changed_can_ignore_a_region_such_as_a_clock():
    a = blank()
    b = a.copy()
    b[860:890, 100:300] = (255, 255, 255)  # clock text changes
    assert frame_changed(a, b, min_mean_diff=0.5) is True
    assert frame_changed(a, b, min_mean_diff=0.5, ignore=[(100, 860, 300, 890)]) is False
