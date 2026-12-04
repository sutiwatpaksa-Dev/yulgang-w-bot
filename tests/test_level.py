"""Character level read from the HUD badge (panel "Lv", 2026-12-04). Real frames only: the tests
skip when tests/frames is missing; synthetic frames cover the "never guess" side."""
import os

import cv2
import numpy as np
import pytest

from bot.vision.level import read_level

KNOWN = {"auto_idle1": 20, "boss_fight1": 21, "disconnected1": 28, "dungeon_equip_variant1": 35,
         "en_hud1": 1, "g3": 5, "guide2": 16, "levelgate1": 17, "newacct_guide1": 1, "q3": 9,
         "th_enhance_done_hud1": 4}


@pytest.mark.parametrize("name,level", sorted(KNOWN.items()))
def test_level_is_read_from_real_frames(name, level):
    path = f"tests/frames/{name}.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    assert read_level(cv2.imread(path)) == level


@pytest.mark.parametrize("name", ["menu1", "th_reputation1", "th_black_caption1", "mount1"])
def test_no_level_on_frames_without_the_badge(name):
    path = f"tests/frames/{name}.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    assert read_level(cv2.imread(path)) is None


def test_blank_and_noisy_frames_read_none():
    assert read_level(np.zeros((900, 1600, 3), np.uint8)) is None
    assert read_level(np.full((900, 1600, 3), 255, np.uint8)) is None
    rng = np.random.default_rng(1)
    assert read_level(rng.integers(0, 255, (900, 1600, 3), dtype=np.uint8)) is None


def test_wrong_size_or_missing_frame_reads_none():
    assert read_level(None) is None
    assert read_level(np.zeros((720, 1280, 3), np.uint8)) is None
