"""D61 (draft): the "ศึกจอมยุทธ์" page (box41 2026-12-10): four opponents sorted by score, each with an orange "ท้าทาย"
button. The reputation condition "เสร็จสิ้นศึกจอมยุทธ์ 5 ครั้ง" needs 5 battles. The bot presses the button of the LAST
(lowest score, rightmost) opponent, at most `arena_challenge_max` times a run; the screens after a press are not
known yet: they go through the usual unknown-screen handling (capture)."""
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
FRAME = ROOT / "tests" / "frames_phone" / "phone_arena_page_box41.png"
BTN = "arena_challenge_button"


def _quest(**kw):
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw), lambda: 100.0)


def _taps(actions):
    return [a.label for a in actions if isinstance(a, Tap)]


def _synthetic():
    return Snapshot(State.ARENA_PAGE, matches={BTN: Match(1441, 700, 1.0)})


def _real():
    if not FRAME.is_file():
        pytest.skip("real frame not present locally")
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(
        cv2.imdecode(np.fromfile(str(FRAME), np.uint8), 1), PKG)


def test_real_frame_is_the_arena_page_with_the_last_opponents_button():
    s = _real()
    assert s.state is State.ARENA_PAGE and BTN in s.matches
    assert abs(s.matches[BTN].x - 1441) < 15 and abs(s.matches[BTN].y - 700) < 15


def test_arena_title_is_on_no_other_real_frame():
    lib = TemplateLibrary(ROOT / "assets" / "templates")
    paths = glob.glob(str(ROOT / "tests" / "frames_phone" / "*.png")) + glob.glob(str(ROOT / "tests" / "frames" / "*.png"))
    paths += glob.glob(str(ROOT / "runtime" / "fleet" / "*" / "captures" / "*.png"))
    d = Detector(lib, PKG)
    bad = [p for p in paths if Path(p).name != FRAME.name
           and d.detect(cv2.imdecode(np.fromfile(p, np.uint8), 1), PKG).state is State.ARENA_PAGE]
    assert not bad, bad


def test_task_off_backs_out_and_never_challenges():
    out = _quest().decide(_synthetic())
    assert _taps(out) == [] and any(isinstance(a, Back) for a in out)


def test_task_on_presses_the_matched_challenge_button_and_waits():
    out = _quest(tasks={"arena": True}).decide(_synthetic())
    t = next(a for a in out if isinstance(a, Tap))
    assert t.label == "arena_challenge" and (t.x, t.y) == (1441, 700)
    assert any(a.__class__.__name__ == "Capture" for a in out)  # a picture of what the press leads to


def test_real_frame_with_the_task_on_presses_the_button():
    assert _taps(_quest(tasks={"arena": True}).decide(_real())) == ["arena_challenge"]


def test_challenges_are_capped_per_run_then_the_page_is_left():
    p = _quest(tasks={"arena": True}, arena_challenge_max=2)
    outs = [p.decide(_synthetic()) for _ in range(3)]
    assert [_taps(o) for o in outs[:2]] == [["arena_challenge"], ["arena_challenge"]]
    assert _taps(outs[2]) == [] and any(isinstance(a, Back) for a in outs[2])


def test_page_without_a_matched_button_is_left_not_guessed():
    out = _quest(tasks={"arena": True}).decide(Snapshot(State.ARENA_PAGE))
    assert _taps(out) == [] and any(isinstance(a, Back) for a in out)


def test_the_reputation_goto_may_be_pressed_until_the_challenge_cap_not_just_once():
    snap = Snapshot(State.REPUTATION_PAGE, matches={"rep_goto_button": Match(1492, 423, 1.0),
                                                    "rep_goto_arena_row": Match(1190, 423, 1.0)})
    p = _quest(tasks={"arena": True}, arena_challenge_max=3, reputation_total_max=40)
    got = []
    for _ in range(4):
        got.append(_taps(p.decide(snap)))
        p.decide(Snapshot(State.FARMING))
    assert got == [["rep_goto_arena"]] * 3 + [[]]
