"""Guide bubble text by its shape, not by a per-device template (2026-12-08, box phones).

The pink "แตะ..." bubble is found by shape/colour (bot.vision.guide); its text used to be told
apart with LDPlayer templates that score only 0.2-0.4 on the phone's rendering, so every phone halted
on bubbles the bot already knew ("เรามาเรียนรู้วิชาตัวเบา", "แตะวิชายุทธ์", "แตะเปิดหน้าอุปกรณ์").
`GuideTextLibrary` compares the white glyph mask of the bubble's inside (resized to a fixed size)
with stored masks: the same text scores 0.67-0.83 on another capture, any other text <= 0.47 (8 real texts)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.policy import Policy
from bot.states.types import Capture, Halt, Snapshot, State, Tap
from bot.vision.guide import find_guide_bubble
from bot.vision.guide_text import GuideTextLibrary, bubble_mask
from bot.vision.templates import Match

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames_phone"  # separate from tests/frames: other tests scan that folder
REFS = ROOT / "assets" / "guide_texts"
PINK = (110, 110, 255)  # BGR


def pill_frame(text: str, x=1300, y=600, w=240, h=57) -> np.ndarray:
    f = np.full((900, 1600, 3), 90, np.uint8)
    cv2.rectangle(f, (x - w // 2, y - h // 2), (x + w // 2, y + h // 2), PINK, -1)
    cv2.putText(f, text, (x - w // 2 + 22, y + 10), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    return f


def save_ref(directory: Path, name: str, frame: np.ndarray) -> None:
    m = find_guide_bubble(frame)
    assert m is not None
    cv2.imwrite(str(directory / f"{name}.png"), (bubble_mask(frame, m) > 0).astype(np.uint8) * 255)


# ---- the classifier -------------------------------------------------------------------------

def make_lib(tmp_path):
    save_ref(tmp_path, "alpha", pill_frame("ALPHA"))
    save_ref(tmp_path, "bravo", pill_frame("BRAVO"))
    return GuideTextLibrary(tmp_path)


def test_names_are_the_file_stems(tmp_path):
    assert make_lib(tmp_path).names == ["alpha", "bravo"]


def test_same_text_is_recognised_even_when_the_bubble_sits_elsewhere(tmp_path):
    lib = make_lib(tmp_path)
    f = pill_frame("BRAVO", x=700, y=300)
    hit = lib.classify(f, find_guide_bubble(f))
    assert hit is not None and hit[0] == "bravo" and hit[1] >= 0.8


def test_a_different_text_is_not_matched(tmp_path):
    lib = make_lib(tmp_path)
    f = pill_frame("ZZZZ")
    assert lib.classify(f, find_guide_bubble(f)) is None


def test_no_references_means_nothing_is_recognised(tmp_path):
    f = pill_frame("ALPHA")
    assert GuideTextLibrary(tmp_path).classify(f, find_guide_bubble(f)) is None


def test_missing_directory_is_an_empty_library(tmp_path):
    assert GuideTextLibrary(tmp_path / "nope").names == []


def test_a_bubble_without_size_is_never_classified(tmp_path):
    lib = make_lib(tmp_path)
    assert lib.classify(pill_frame("ALPHA"), Match(1300, 600, 0.8)) is None


def test_the_mask_has_a_fixed_size_and_marks_only_the_glyphs():
    f = pill_frame("ALPHA")
    mask = bubble_mask(f, find_guide_bubble(f))
    assert mask.shape == (40, 240)
    assert 0.02 < float((mask > 0).mean()) < 0.5  # glyphs, not the pink body


# ---- the policy: what each recognised bubble does -------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def quest_policy(**kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def bubble_snap(cls: str) -> Snapshot:
    return Snapshot(State.GUIDE_HINT, matches={"guide_bubble": Match(1300, 600, 0.8, 162, 57),
                                               f"guide_text:{cls}": Match(1300, 600, 0.95)})


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


@pytest.mark.parametrize("cls,point", [("more", "more_button"), ("skills", "skills_button"),
                                       ("equipopen", "gear_icon"), ("equip", "gear_icon")])
def test_a_recognised_bubble_taps_the_button_it_names(cls, point):
    p, cfg, _ = quest_policy()
    assert taps(p.decide(bubble_snap(cls))) == [cfg.point(point)]


@pytest.mark.parametrize("cls", ["mainquest", "tipwarp", "selectplayer", "expdungeon"])
def test_a_tip_bubble_never_halts_and_is_not_acted_on(cls):
    p, cfg, clock = quest_policy(guide_unknown_grace_s=30)
    for t in range(0, 400, 6):          # it stays on screen for minutes: still not a stop
        clock.t = t
        actions = p.decide(bubble_snap(cls))
        assert not any(isinstance(a, (Halt, Capture)) for a in actions)
        assert taps(actions) in ([], [cfg.point("quest_panel")])  # only the normal quest-panel tap


def test_an_unrecognised_bubble_still_halts_after_the_grace_period():
    p, _, clock = quest_policy(guide_unknown_grace_s=30)
    unknown = Snapshot(State.GUIDE_HINT, matches={"guide_bubble": Match(1300, 600, 0.8, 162, 57)})
    p.decide(unknown)
    clock.t = 20
    assert not any(isinstance(a, Halt) for a in p.decide(unknown))
    clock.t = 31
    assert any(isinstance(a, Halt) for a in p.decide(unknown))


# ---- real phone frames (2026-12-03 / 12-08; not in git, skipped without them) ------------------

needs_frames = pytest.mark.skipif(not (FRAMES / "phone_guide_equip_box53.png").is_file(),
                                  reason="phone frames not present locally")
REAL = {  # frame -> the text the bubble shows
    "phone_guide_equip_box53": "equip",
    "phone_guide_expdungeon_box01": "expdungeon",
    # a different capture of the same text than the one its reference was cut from
    "phone_guide_equip_box53_b": "equip",
    "phone_guide_more_b": "more",
    "phone_guide_skills_b": "skills",
    "phone_guide_mainquest_b": "mainquest",
}


def load(name):
    return cv2.imdecode(np.fromfile(str(FRAMES / f"{name}.png"), np.uint8), cv2.IMREAD_COLOR)


@needs_frames
@pytest.mark.parametrize("frame,cls", sorted(REAL.items()))
def test_shipped_references_recognise_the_real_phone_bubbles(frame, cls):
    lib = GuideTextLibrary(REFS)
    img = load(frame)
    hit = lib.classify(img, find_guide_bubble(img))
    assert hit is not None and hit[0] == cls


@needs_frames
def test_detector_reports_the_recognised_bubble_text():
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    det = Detector(TemplateLibrary(ROOT / "assets" / "templates"), "com.efun.aerxjhw.sea")
    snap = det.detect(load("phone_guide_equip_box53"), "com.efun.aerxjhw.sea")
    assert snap.state is State.GUIDE_HINT and "guide_text:equip" in snap.matches


def test_the_shipped_reference_set_has_the_texts_seen_on_the_phones():
    names = set(GuideTextLibrary(REFS).names)
    assert {"more", "skills", "equip", "equipopen", "mainquest", "tipwarp", "selectplayer",
            "expdungeon"} <= names
