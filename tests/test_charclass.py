"""bot.vision.charclass: the class row of the character page (real frames; skipped when absent)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.vision.charclass import read_class
from bot.vision.templates import TemplateLibrary

FRAMES = Path(__file__).parent / "frames"
CASES = {"sword": "th_char_page_sword.png", "ninja": "th_char_page_ninja.png",
         "spear": "th_char_page_spear.png", "saber": "th_char_page_saber.png", "harp": "th_char_page_harp.png",
         "healer": "th_char_page1.png", "archer": "th_char_page_archer.png"}


def frame(name):
    p = FRAMES / name
    if not p.exists():
        pytest.skip(f"{name} not on this machine")
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


@pytest.fixture(scope="module")
def lib():
    return TemplateLibrary("assets/templates")


@pytest.mark.parametrize("cls,name", CASES.items())
def test_reads_each_class(lib, cls, name):
    assert read_class(lib, frame(name)) == cls


def test_other_pages_are_unknown(lib):
    for n in ("th_skills_class_row1.png", "boss_page1.png"):
        assert read_class(lib, frame(n)) is None
