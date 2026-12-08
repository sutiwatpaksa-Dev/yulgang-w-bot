"""Dim "continuous mode" frames (2026-12-08, box phones): the game darkens the whole picture
(mean grey 3-14 of 255), so the white-glyph masks of the templates found nothing and the bot read
the screen as FARMING with HP 0 / LOADING, never woke the game and never saw the reward button.

`lift_dim` brightens such a frame before the *white* masks are applied; bright frames and
near-black frames (loading, fades) are left alone."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.states.detector import Detector
from bot.states.types import State
from bot.vision.frames import lift_dim
from bot.vision.templates import TemplateLibrary, TemplateSpec

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames_phone"  # separate from tests/frames: other tests scan that folder
TEMPLATES = ROOT / "assets" / "templates"


def dim_frame(peak: int, bg: int = 3) -> np.ndarray:
    f = np.full((900, 1600, 3), bg, np.uint8)
    f[400:420, 700:900] = peak  # a bar of "text"
    return f


# ---- lift_dim: the gain rule ---------------------------------------------------------------

def test_bright_frame_is_unchanged():
    f = dim_frame(255, bg=120)
    assert lift_dim(f) is f


def test_a_dark_scene_with_small_bright_text_is_unchanged():
    # night / cave: dark background but the text is still white. Lifting this one would turn the
    # whole scene white and destroy the glyph mask (tests/test_template_specs.py caught it).
    f = np.full((900, 1600, 3), 45, np.uint8)
    f[200:230, 300:420] = 255
    assert lift_dim(f) is f


def test_near_black_frame_is_unchanged():
    f = dim_frame(6, bg=1)  # loading / fade: nothing to read, do not amplify noise
    assert lift_dim(f) is f


def test_dim_frame_is_lifted_so_its_peak_reaches_text_brightness():
    out = lift_dim(dim_frame(25))
    assert out is not None and int(out.max()) >= 250
    assert out.shape == (900, 1600, 3) and out.dtype == np.uint8


def test_gain_is_capped():
    out = lift_dim(dim_frame(9))   # 255/9 = 28 -> capped at 20
    assert int(out.max()) <= 9 * 20 + 1


def test_does_not_modify_the_input_frame():
    f = dim_frame(25)
    before = f.copy()
    lift_dim(f)
    assert np.array_equal(f, before)


# ---- TemplateLibrary: white-mask templates are found on a dim frame ---------------------------

def make_library(tmp_path, pre="white"):
    t = np.zeros((20, 60, 3), np.uint8)
    t[4:16, 6:54] = 255           # white block with a dark rim: a trivially recognisable glyph shape
    t[8:12, 20:40] = 0
    cv2.imwrite(str(tmp_path / "glyph.png"), t)
    return TemplateLibrary(tmp_path, {"glyph": TemplateSpec(0.8, None, pre)}), t


def dim_with_glyph(template: np.ndarray, level: int, bg: int = 3) -> np.ndarray:
    f = np.full((900, 1600, 3), bg, np.uint8)
    scaled = (template.astype(np.float32) * level / 255.0).astype(np.uint8)
    f[300:320, 500:560] = np.maximum(scaled, bg)
    f[100:140, 100:900] = level   # other dim content (HUD / chat): the lift is measured on the whole frame
    return f


def test_white_template_is_found_on_a_dim_frame(tmp_path):
    lib, t = make_library(tmp_path)
    m = lib.find(dim_with_glyph(t, 25), "glyph")
    assert m is not None and abs(m.x - 530) <= 3 and abs(m.y - 310) <= 3


def test_dim_frame_without_the_glyph_has_no_match(tmp_path):
    lib, _ = make_library(tmp_path)
    assert lib.find(np.full((900, 1600, 3), 25, np.uint8), "glyph") is None


def test_black_frame_has_no_match(tmp_path):
    lib, _ = make_library(tmp_path)
    assert lib.find(np.zeros((900, 1600, 3), np.uint8), "glyph") is None


def test_bright_frame_matching_is_unchanged(tmp_path):
    lib, t = make_library(tmp_path)
    f = np.full((900, 1600, 3), 40, np.uint8)
    f[300:320, 500:560] = t
    assert lib.find(f, "glyph") is not None


def test_the_lift_is_computed_once_per_frame(tmp_path, monkeypatch):
    import bot.vision.templates as tpl
    lib, t = make_library(tmp_path)
    calls = []
    real = tpl.lift_dim
    monkeypatch.setattr(tpl, "lift_dim", lambda f: calls.append(1) or real(f))
    f = dim_with_glyph(t, 25)
    for _ in range(5):
        lib.find(f, "glyph")
    assert len(calls) == 1


# ---- real phone frames (2026-12-08; not in git, skipped without tests/frames) -------------------

needs_frames = pytest.mark.skipif(not (FRAMES / "phone_dim_box44.png").is_file(),
                                  reason="phone frames not present locally")


def load(name):
    return cv2.imdecode(np.fromfile(str(FRAMES / f"{name}.png"), np.uint8), cv2.IMREAD_COLOR)


@needs_frames
@pytest.mark.parametrize("name", ["phone_dim_box41", "phone_dim_box42", "phone_dim_box44",
                                  "phone_dim_box49", "phone_dim_box53", "phone_dim_box56"])
def test_dim_continuous_mode_frames_are_auto_mode(name):
    det = Detector(TemplateLibrary(TEMPLATES), "com.efun.aerxjhw.sea")
    snap = det.detect(load(name), "com.efun.aerxjhw.sea")
    assert snap.state is State.AUTO_MODE and "auto_mode_title" in snap.matches


@needs_frames
def test_dim_reward_dialog_finds_its_close_button():
    det = Detector(TemplateLibrary(TEMPLATES), "com.efun.aerxjhw.sea")
    snap = det.detect(load("phone_dim_reward_box41"), "com.efun.aerxjhw.sea")
    assert snap.state is State.DUNGEON_RESULT and "reward_btn_close" in snap.matches
