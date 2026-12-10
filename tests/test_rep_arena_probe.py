"""The reputation condition "เสร็จสิ้นศึกจอมยุทธ์ N ครั้ง" (box41 rank III, 2026-12-10). The mode is new and unseen: the
`arena` task is OFF unless a config names it, and then the bot presses the game's own "ไป" ONCE (exploration) so the
unfamiliar screen it leads to is captured; nothing plays the mode itself."""
import glob
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig, TASKS, default_tasks
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Back, Snapshot, State, Tap
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
PKG = "com.efun.aerxjhw.sea"
FRAME = ROOT / "tests" / "frames_phone" / "phone_reputation_arena_row_box41.png"
ROW = "rep_goto_arena_row"


def _quest(**kw):
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw), lambda: 100.0)


def _taps(actions):
    return [a.label for a in actions if isinstance(a, Tap)]


def _synthetic():
    return Snapshot(State.REPUTATION_PAGE, matches={"rep_goto_button": Match(1492, 423, 1.0), ROW: Match(1190, 423, 1.0),
                                                    "rep_promote_button": Match(1311, 811, 1.0)})


def _real():
    if not FRAME.is_file():
        pytest.skip("real frame not present locally")
    return Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(
        cv2.imdecode(np.fromfile(str(FRAME), np.uint8), 1), PKG)


def test_arena_is_a_known_task_and_off_by_default_even_in_quest_mode():
    assert "arena" in TASKS
    assert default_tasks("quest")["arena"] is False
    assert BotConfig(ldplayer_path="x", mode="quest", tasks={"arena": True}).task_on("arena") is True


def test_real_frame_finds_the_arena_row_beside_its_goto_button():
    s = _real()
    assert s.state is State.REPUTATION_PAGE and ROW in s.matches and "rep_goto_button" in s.matches
    assert abs(s.matches[ROW].y - s.matches["rep_goto_button"].y) < 35


def test_the_arena_row_template_is_on_no_other_real_frame():
    lib = TemplateLibrary(ROOT / "assets" / "templates")
    paths = glob.glob(str(ROOT / "tests" / "frames_phone" / "*.png")) + glob.glob(str(ROOT / "tests" / "frames" / "*.png"))
    paths += glob.glob(str(ROOT / "runtime" / "fleet" / "*" / "captures" / "*.png"))
    paths += glob.glob(str(ROOT / "runtime" / "frames_collect" / "*" / "*.png"))
    hits = []
    for p in paths:
        f = cv2.imdecode(np.fromfile(p, np.uint8), 1)
        if f is not None and lib.find(f, ROW) is not None and Path(p).name != FRAME.name:
            hits.append(p)
    # the same reputation page seen again in later collected frames is fine; any OTHER screen is not
    d = Detector(lib, PKG)
    bad = [p for p in hits if d.detect(cv2.imdecode(np.fromfile(p, np.uint8), 1), PKG).state is not State.REPUTATION_PAGE]
    assert not bad, bad


def test_with_the_task_off_the_arena_row_is_never_followed():
    out = _quest().decide(_synthetic())
    assert "rep_goto_arena" not in _taps(out) and "rep_promote_button" not in _taps(out)
    assert any(isinstance(a, Back) for a in out)


def test_with_the_task_on_it_presses_goto_once_then_leaves_the_page():
    p = _quest(tasks={"arena": True})
    out = p.decide(_synthetic())
    assert _taps(out) == ["rep_goto_arena"]
    t = next(a for a in out if isinstance(a, Tap))
    assert (t.x, t.y) == (1492, 423)
    p.decide(Snapshot(State.FARMING))  # left the page; later visits are never a second probe
    again = p.decide(_synthetic())
    assert "rep_goto_arena" not in _taps(again) and any(isinstance(a, Back) for a in again)


def test_real_frame_with_the_task_on_presses_goto():
    out = _quest(tasks={"arena": True}).decide(_real())
    assert _taps(out) == ["rep_goto_arena"]
