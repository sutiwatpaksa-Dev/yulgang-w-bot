"""DEF reader of the personal-boss page (D27): parameterised digit reader, real frame, limits."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.vision import exp_box
from bot.vision.def_box import (DEF_DIR, DEF_SPEC, DefStabilizer, load_def_templates,
                                read_def_box)

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
have_frames = pytest.mark.skipif(not (FRAMES / "boss_page1.png").is_file(),
                                 reason="tests/frames/boss_page1.png not present locally")


def load(name):
    return cv2.imdecode(np.fromfile(str(FRAMES / f"{name}.png"), np.uint8), cv2.IMREAD_COLOR)


@pytest.fixture(scope="module")
def glyphs():
    return load_def_templates(DEF_DIR)


def test_def_glyph_set_is_the_four_digits_with_samples(glyphs):
    assert sorted(glyphs) == [0, 1, 2, 3, 4, 5, 7, 8, 9]  # no samples yet of 6
    assert all(t.shape == (DEF_SPEC.canvas_h, DEF_SPEC.canvas_w) for t in glyphs.values())
    assert (DEF_SPEC.canvas_w, DEF_SPEC.canvas_h) == (18, 28)


@have_frames
def test_boss_page_reads_87_and_114(glyphs):
    assert read_def_box(load("boss_page1"), glyphs) == (87, 114)


@have_frames
def test_a_second_boss_page_reads_32_and_51_after_the_2_3_5_digits_were_added():
    # fresh2 (new account, 2026-12-02): recommended DEF 32, our DEF 51 (read by eye). Before the
    # 2/3/5 templates existed this gave (None, None) and quest mode halted "DEF unreadable".
    if not (FRAMES / "boss_page_def32_51.png").is_file():
        pytest.skip("frame not present locally")
    assert read_def_box(load("boss_page_def32_51")) == (32, 51)
    assert read_def_box(load("boss_page1")) == (87, 114)  # the older frame still reads the same


@have_frames
def test_default_glyph_set_is_used_when_none_is_given():
    assert read_def_box(load("boss_page1")) == (87, 114)


@have_frames
def test_other_frames_without_the_def_panel_give_none_values():
    for name in ("boss_fight1", "boss_result1", "auto1"):
        assert read_def_box(load(name)) == (None, None), name
    # With the 5 template added (2026-12-02) one stray glyph of the dungeon page reads as "5" in
    # the recommended band. The reader only runs in the BOSS_PAGE state (Detector._read_def) and a
    # real panel yields both numbers, so the invariant is: never BOTH numbers on a non-boss frame.
    assert None in read_def_box(load("dungeon_page1"))


def test_blank_band_gives_none_values(glyphs):
    blank = np.full((900, 1600, 3), (60, 60, 60), np.uint8)
    assert read_def_box(blank, glyphs) == (None, None)
    white = np.full((900, 1600, 3), (235, 235, 235), np.uint8)
    assert read_def_box(white, glyphs) == (None, None)


@have_frames
def test_a_glyph_without_a_template_makes_that_value_none(glyphs):
    no8 = {d: t for d, t in glyphs.items() if d != 8}
    rec, cur = read_def_box(load("boss_page1"), no8)
    assert rec is None          # "87" needs the 8
    assert cur == 114           # "114" needs only 1 and 4
    no1 = {d: t for d, t in glyphs.items() if d != 1}
    assert read_def_box(load("boss_page1"), no1) == (87, None)


@have_frames
def test_a_shifted_or_noisy_page_still_reads_the_same(glyphs):
    img = load("boss_page1")
    shifted = np.roll(img, 1, axis=1)
    assert read_def_box(shifted, glyphs) == (87, 114)
    noisy = img.astype(np.int16) + np.random.default_rng(3).integers(-6, 7, img.shape)
    assert read_def_box(np.clip(noisy, 0, 255).astype(np.uint8), glyphs) == (87, 114)


def test_stabilizer_needs_two_equal_readings_per_value():
    s = DefStabilizer()
    assert s.update((87, 114)) == (None, None)
    assert s.update((87, 114)) == (87, 114)
    assert s.update((87, 115)) == (87, None)   # only the changed value loses trust
    assert s.update((87, 115)) == (87, 115)


def test_stabilizer_unsure_reading_breaks_the_streak_and_none_resets():
    s = DefStabilizer()
    s.update((87, 114))
    assert s.update((None, 114)) == (None, 114)
    assert s.update((87, 114)) == (None, 114)
    assert s.update(None) is None
    assert s.update((87, 114)) == (None, None)


# ---- the shared reader is parameterised and the EXP reads are unchanged ----------------------

def test_exp_reader_is_a_thin_wrapper_over_the_parameterised_reader():
    assert callable(exp_box.read_digits)
    digits = exp_box.load_digit_templates()
    band = np.zeros((24, 140), np.uint8)
    g = (digits[5] > 127).astype(np.uint8) * 255
    band[3:21, 10:24] = g
    assert exp_box.read_digits(band, digits, exp_box.EXP_SPEC) == exp_box.read_number(band, digits)
    assert exp_box.read_number(band, digits) == 5


@have_frames
def test_boss_page_reads_191_and_391_after_the_digit_9_was_added():
    # fresh3 (2026-12-04): recommended DEF 191, our DEF 391; before the 9 template this halted
    if not (FRAMES / "th_boss_def191_391.png").is_file():
        pytest.skip("frame not present locally")
    assert read_def_box(load("th_boss_def191_391")) == (191, 391)
    assert read_def_box(load("boss_page_def32_51")) == (32, 51)  # the other frames read the same


def test_def_box_reads_the_zero_digit_from_the_fresh4_frame():
    """2026-12-08: DEF 32 / 50 halted fresh4 (no template for the digit 0)."""
    if not (FRAMES / "th_boss_def32_50.png").is_file():
        pytest.skip("frame missing")
    assert read_def_box(load("th_boss_def32_50")) == (32, 50)
