"""D57 extension: the reputation promotion condition "ตีบวกอุปกรณ์ N ครั้ง" (seen on box41, 2026-12-10, rank III
quest "อัปชื่อเสียงถึงคนร่อนเร่ III"). Only the gem and the level-farm rows were known, so the bot pressed Back
on this page and re-opened it from the quest row every ~15 s. The game's own "ไป" next to the row leads to the
enhance page, where the enhance task takes over."""
import glob
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Halt, Snapshot, State, Tap
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
PKG = "com.efun.aerxjhw.sea"
FRAME = ROOT / "tests" / "frames_phone" / "phone_reputation_enhance_row_box41.png"
ROW = "rep_goto_enhance_row"


def _frame():
    if not FRAME.is_file():
        pytest.skip("real frame not present locally")
    return cv2.imdecode(np.fromfile(str(FRAME), np.uint8), 1)


def _snap():
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(_frame(), PKG)


def _quest(**kw):
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw), lambda: 100.0)


def _synthetic(row_y=361, goto_y=360):
    m = {"rep_goto_button": Match(1492, goto_y, 1.0), ROW: Match(1205, row_y, 1.0)}
    return Snapshot(State.REPUTATION_PAGE, matches=m)


def _taps(actions):
    return [a.label for a in actions if isinstance(a, Tap)]


# ---- vision (real frame) ----------------------------------------------------------------------------

def test_real_reputation_page_finds_the_enhance_row_level_with_the_goto_button():
    s = _snap()
    assert s.state is State.REPUTATION_PAGE
    assert ROW in s.matches and "rep_goto_button" in s.matches
    assert abs(s.matches[ROW].y - s.matches["rep_goto_button"].y) < 35


def test_the_enhance_row_template_is_not_found_on_any_other_real_frame():
    lib = TemplateLibrary(ROOT / "assets" / "templates")
    paths = glob.glob(str(ROOT / "tests" / "frames_phone" / "*.png")) + glob.glob(str(ROOT / "tests" / "frames" / "*.png"))
    paths += glob.glob(str(ROOT / "runtime" / "fleet" / "*" / "captures" / "*.png"))
    # the lock screen frame is the SAME reputation page dimmed (the row is really behind it); the detector
    # tests the lock key first, so such a frame is LOCK_SCREEN, never the reputation page
    same_page = {FRAME.name, "phone_lock_on_reputation_box41.png"}
    others = [p for p in paths if Path(p).name not in same_page]
    if not others:
        pytest.skip("no other real frames locally")
    hits = []
    for p in others:
        f = cv2.imdecode(np.fromfile(p, np.uint8), 1)
        if f is not None and lib.find(f, ROW) is not None:
            hits.append(Path(p).name)
    assert not hits, hits


def test_the_lock_screen_over_the_reputation_page_is_still_the_lock_screen():
    f = ROOT / "tests" / "frames_phone" / "phone_lock_on_reputation_box41.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    snap = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(
        cv2.imdecode(np.fromfile(str(f), np.uint8), 1), PKG)
    assert snap.state is State.LOCK_SCREEN


# ---- policy ----------------------------------------------------------------------------------------

def test_real_page_presses_the_goto_of_the_enhance_row():
    out = _quest().decide(_snap())
    assert _taps(out) == ["rep_goto_enhance"]
    t = next(a for a in out if isinstance(a, Tap))
    assert abs(t.x - 1492) < 20 and abs(t.y - 360) < 15


def test_goto_is_pressed_at_the_matched_button_not_a_remembered_point():
    out = _quest().decide(_synthetic(row_y=420, goto_y=425))
    t = next(a for a in out if isinstance(a, Tap))
    assert (t.x, t.y) == (1492, 425) and t.label == "rep_goto_enhance"


def test_a_goto_button_on_another_row_is_not_followed():
    out = _quest().decide(_synthetic(row_y=361, goto_y=470))
    assert _taps(out) == [] and any(isinstance(a, Back) for a in out)


def test_with_the_enhance_task_off_the_page_is_left_not_followed():
    out = _quest(tasks={"enhance": False}).decide(_synthetic())
    assert _taps(out) == [] and any(isinstance(a, Back) for a in out)


def test_promote_is_never_pressed_while_the_enhance_condition_is_open():
    s = _synthetic()
    s.matches["rep_promote_button"] = Match(1310, 810, 1.0)
    out = _quest(tasks={"enhance": False}).decide(s)
    assert "rep_promote_button" not in _taps(out)


def test_a_goto_loop_on_the_enhance_row_ends_in_a_halt():
    p = _quest(reputation_total_max=2, reputation_taps_per_visit=9)
    outs = [p.decide(_synthetic()) for _ in range(3)]
    assert any(isinstance(a, Halt) for a in outs[-1]) and any(isinstance(a, Capture) for a in outs[-1])


# ---- the press cap counts per promotion, not per run -------------------------------------------------

def test_a_successful_promotion_resets_the_press_cap():
    """box41 2026-12-10: one rank-up (conditions' "ไป" + "เสร็จสิ้น" + claim + promote) used all 12 presses of the
    run and the NEXT rank halted. The tap-to-continue screen right after "เลื่อนขั้น" is the success sign."""
    p = _quest(reputation_total_max=3, reputation_taps_per_visit=9)
    ready = Snapshot(State.REPUTATION_PAGE, matches={"rep_ready_button": Match(1484, 362, 1.0),
                                                     "rep_promote_button": Match(1311, 811, 1.0)})
    for _ in range(3):
        assert _taps(p.decide(ready))
    assert any(isinstance(a, Halt) for a in p.decide(ready))  # the cap still catches a real loop
    p = _quest(reputation_total_max=3, reputation_taps_per_visit=9)
    only_promote = Snapshot(State.REPUTATION_PAGE, matches={"rep_promote_button": Match(1311, 811, 1.0)})
    for _ in range(3):
        p.decide(only_promote)
    p.decide(Snapshot(State.TAP_TO_CONTINUE))  # promote was the last press, then the continue screen
    assert _taps(p.decide(only_promote)) == ["rep_promote_button"]


def test_tap_to_continue_without_a_promote_press_does_not_reset_the_cap():
    p = _quest(reputation_total_max=2, reputation_taps_per_visit=9)
    ready = Snapshot(State.REPUTATION_PAGE, matches={"rep_ready_button": Match(1484, 362, 1.0)})
    p.decide(ready); p.decide(ready)
    p.decide(Snapshot(State.TAP_TO_CONTINUE))
    assert any(isinstance(a, Halt) for a in p.decide(ready))


# ---- the game's equipment card over the page: "ตีบวกเดี๋ยวนี้" -------------------------------------------
CARDS = ["phone_reputation_card_boots_box41.png", "phone_reputation_card_armor_ring_box41.png"]
CARD = "rep_card_enhance_button"


def _card_snap(name):
    f = ROOT / "tests" / "frames_phone" / name
    if not f.is_file():
        pytest.skip("real frame not present locally")
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(
        cv2.imdecode(np.fromfile(str(f), np.uint8), 1), PKG)


@pytest.mark.parametrize("name", CARDS)
def test_card_button_is_found_on_the_reputation_page_with_the_card_open(name):
    s = _card_snap(name)
    assert s.state is State.REPUTATION_PAGE and CARD in s.matches
    assert abs(s.matches[CARD].x - 1217) < 12 and abs(s.matches[CARD].y - 735) < 12


@pytest.mark.parametrize("name", CARDS)
def test_policy_presses_the_card_button_instead_of_backing_out(name):
    out = _quest().decide(_card_snap(name))
    assert _taps(out) == ["rep_card_enhance"]


def test_card_button_is_not_found_on_the_page_without_a_card():
    s = _snap()
    assert CARD not in s.matches


def test_card_button_follows_the_enhance_switch_and_is_capped():
    s = Snapshot(State.REPUTATION_PAGE, matches={CARD: Match(1217, 735, 1.0)})
    assert _taps(_quest(tasks={"enhance": False}).decide(s)) == []
    p = _quest(reputation_total_max=2, reputation_taps_per_visit=9)
    outs = [p.decide(s) for _ in range(3)]
    assert _taps(outs[0]) == ["rep_card_enhance"] and any(isinstance(a, Halt) for a in outs[-1])
