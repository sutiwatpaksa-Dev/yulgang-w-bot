"""D58: the skills-page finders on real frames of each verified class (skipped when a frame is absent)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.vision.reddot import classify_skill_dots, find_red_dots
from bot.vision.templates import TemplateLibrary

FRAMES = Path(__file__).parent / "frames"


def load(name):
    p = FRAMES / name
    if not p.exists():
        pytest.skip(f"{name} not on this machine")
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


def test_archer_skills_page_finders():
    f = load("th_skills_archer1.png")
    lib = TemplateLibrary("assets/templates")
    assert lib.find(f, "skills_page_title") is not None
    train = lib.find(f, "skill_train_button")
    assert train is not None and abs(train.x - 1312) <= 6 and abs(train.y - 827) <= 6
    d = classify_skill_dots(find_red_dots(f))
    # the two tab dots and the trainable slot (dot + (-60,21) / (-44,44) land on the tab / slot centres)
    assert abs(d["red_dot_tab"].x - 60 - 281) <= 6 and abs(d["red_dot_tab_2"].x - 60 - 415) <= 6
    assert abs(d["red_dot_slot"].x - 44 - 555) <= 6 and abs(d["red_dot_slot"].y + 44 - 300) <= 6


def test_sword_skills_page_finders():
    f = load("th_skills_sword1.png")
    lib = TemplateLibrary("assets/templates")
    assert lib.find(f, "skills_page_title") is not None
    train = lib.find(f, "skill_train_button")
    assert train is not None and abs(train.x - 1312) <= 6 and abs(train.y - 827) <= 6
    d = classify_skill_dots(find_red_dots(f))
    assert abs(d["red_dot_tab"].x - 60 - 281) <= 6 and abs(d["red_dot_slot"].x - 44 - 554) <= 6
    assert "red_dot_tab_2" not in d


def test_spear_skills_page_finders():
    f = load("th_skills_spear1.png")
    lib = TemplateLibrary("assets/templates")
    assert lib.find(f, "skills_page_title") is not None
    train = lib.find(f, "skill_train_button")
    assert train is not None and abs(train.x - 1312) <= 6 and abs(train.y - 827) <= 6
    d = classify_skill_dots(find_red_dots(f))
    assert abs(d["red_dot_tab"].x - 60 - 281) <= 6 and abs(d["red_dot_tab_2"].x - 60 - 415) <= 6
    assert abs(d["red_dot_slot"].x - 44 - 554) <= 6


def test_ninja_skills_page_finders():
    """Support tab selected, first slot trainable; the tab dot under the game's own guide bubble may be
    missed by the dot finder, so only the slot and the train button are asserted."""
    f = load("th_skills_ninja1.png")
    lib = TemplateLibrary("assets/templates")
    assert lib.find(f, "skills_page_title") is not None
    train = lib.find(f, "skill_train_button")
    assert train is not None and abs(train.x - 1312) <= 6 and abs(train.y - 827) <= 6
    d = classify_skill_dots(find_red_dots(f))
    assert abs(d["red_dot_slot"].x - 44 - 554) <= 6 and abs(d["red_dot_slot"].y + 44 - 300) <= 6


def test_harp_skills_page_finders():
    """Harp starts on the support tab: one tab dot (the right tab), one trainable slot."""
    f = load("th_skills_harp1.png")
    lib = TemplateLibrary("assets/templates")
    assert lib.find(f, "skills_page_title") is not None
    train = lib.find(f, "skill_train_button")
    assert train is not None and abs(train.x - 1312) <= 6 and abs(train.y - 827) <= 6
    d = classify_skill_dots(find_red_dots(f))
    assert abs(d["red_dot_slot"].x - 44 - 554) <= 6 and "red_dot_tab" in d


def test_saber_skills_page_finders():
    f = load("th_skills_saber1.png")
    lib = TemplateLibrary("assets/templates")
    assert lib.find(f, "skills_page_title") is not None
    train = lib.find(f, "skill_train_button")
    assert train is not None and abs(train.x - 1312) <= 6 and abs(train.y - 827) <= 6
    d = classify_skill_dots(find_red_dots(f))
    assert abs(d["red_dot_tab"].x - 60 - 281) <= 6 and abs(d["red_dot_tab_2"].x - 60 - 415) <= 6
    assert abs(d["red_dot_slot"].x - 44 - 554) <= 6


def test_archer_is_now_allowed_to_train_skills():
    from bot.classes import task_allowed_for_class as ok
    assert ok("skills", "archer") and ok("skills", "healer")
    assert ok("skills", "sword") and ok("skills", "spear") and ok("skills", "ninja") and ok("skills", "harp") and ok("skills", "saber") and not ok("qi_upgrade", "archer")
