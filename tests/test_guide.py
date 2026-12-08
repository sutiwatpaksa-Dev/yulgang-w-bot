from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.vision.guide import find_guide_bubble

PINK = (122, 125, 246)  # BGR of the game's tutorial bubble


def blank(w=1600, h=900):
    img = np.empty((h, w, 3), np.uint8)
    img[:] = (30, 90, 40)
    return img


def bubble(frame, x, y, w=162, h=53, color=PINK):
    cv2.rectangle(frame, (x, y), (x + w, y + h), color, -1)
    cv2.rectangle(frame, (x + 20, y + 15), (x + w - 20, y + h - 15), (255, 255, 255), -1)  # text
    return frame


def test_finds_a_pink_bubble_and_returns_its_centre():
    m = find_guide_bubble(bubble(blank(), 1280, 510))
    assert m is not None
    assert abs(m.x - (1280 + 81)) <= 3 and abs(m.y - (510 + 26)) <= 3
    assert abs(m.w - 163) <= 4 and abs(m.h - 54) <= 4  # size is reported for target offsets


def test_works_on_a_smaller_screen_in_reference_coordinates():
    small = cv2.resize(bubble(blank(), 1280, 510), (800, 450), interpolation=cv2.INTER_AREA)
    m = find_guide_bubble(small)
    assert m is not None and abs(m.x - 1361) <= 6 and abs(m.y - 536) <= 6


@pytest.mark.parametrize("shape", ["square", "thin", "tiny", "grey"])
def test_other_blobs_are_not_bubbles(shape):
    f = blank()
    if shape == "square":
        cv2.rectangle(f, (500, 300), (620, 420), PINK, -1)   # 120x120: character hair, not a bubble
    elif shape == "thin":
        cv2.rectangle(f, (500, 300), (900, 320), PINK, -1)   # banner line
    elif shape == "tiny":
        cv2.rectangle(f, (500, 300), (560, 330), PINK, -1)
    else:
        bubble(f, 500, 300, color=(128, 128, 128))
    assert find_guide_bubble(f) is None


def test_picks_the_largest_when_there_are_two():
    f = bubble(bubble(blank(), 100, 100, 150, 50), 800, 500, 215, 56)
    m = find_guide_bubble(f)
    assert abs(m.x - (800 + 107)) <= 4


def test_blank_frame_has_no_bubble():
    assert find_guide_bubble(blank()) is None


# ---- real frames (local only) --------------------------------------------------------

FRAMES = Path(__file__).resolve().parent.parent / "tests" / "frames"
WITH_BUBBLE = {"mk2": (541, 235), "mk5": (548, 235), "mk7": (547, 234),
               "s3": (1367, 534), "skill0": (1349, 537),
               "quit1": (1366, 535), "guide2": (1360, 539),
               # new account: "แตะเพื่อเริ่มเควสหลักสิ" bubble (unmapped text, never tapped)
               "newacct_guide1": (562, 235), "newacct_ingame_lv1": (554, 235),
               # "เรามาเรียนรู้วิชาตัวเบากันเถอะ" (light-body skill quest), unmapped, never tapped
               "newacct_lv5_frogs1": (1290, 337),
               # skills page, "เลือกซัพพอร์ต" bubble (arrow points at the support tab)
               "newacct_support_guide1": (659, 197), "newacct_skills_page2": (655, 199),
               # skills page, "เลือกวิชายุทธ์ที่เรียนรู้ได้" (shape finder sees it; the page's own
               # script, not the bubble table, handles it)
               "newacct_skills_page3": (549, 162),
               # pink tip bubbles ("ดันเจี้ยน EXP เปิดแล้ว" etc.): real bubbles, unmapped texts
               "levelgate1": (1184, 184), "guide_tip1": (530, 377),
               # the personal-boss page's own bubble "เลือกแท็บส่วนตัว!" (boss_guide1's bubble
               # merges with the HUD icons above it, so the shape finder does not see it)
               "boss_page1": (387, 129), "th_boss_def32_50": (379, 129),
               "th_guide_equip1": (1323, 638),
               # the skills page's own bubble "เลือกซัพพอร์ต" (D49 frame)
               "th_skills_both_dots1": (660, 199)}  # quit dialog over a field that also shows the bubble


@pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")
def test_real_frames_bubble_present_and_absent():
    for p in sorted(FRAMES.glob("*.png")):
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        m = find_guide_bubble(img)
        if p.stem in WITH_BUBBLE:
            assert m is not None, p.stem
            ex, ey = WITH_BUBBLE[p.stem]
            assert abs(m.x - ex) <= 6 and abs(m.y - ey) <= 6, (p.stem, m)
        else:
            assert m is None, f"false positive in {p.stem}: {m}"
