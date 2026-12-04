"""EXP/min + damage/s box reader (D25): real frames, synthetic digits, stabiliser, detector,
policy and config. Real-frame tests skip when tests/frames is absent."""
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import ConfigError, BotConfig, load_config
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Snapshot, State, Tap
from bot.vision.exp_box import (DIGITS_DIR, ExpReading, ExpStabilizer, load_digit_templates,
                                read_exp_box, read_number)
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"

# frame -> (EXP/min, damage/s) read off the screenshots by eye
TRUTH = {
    "auto1": (0, 0), "auto_idle1": (0, 0), "field_lv20": (0, 0),
    "s6": (65, 4), "guide_tip1": (119, 86), "g3": (183, 11),
    "indungeon1": (274, 108), "indungeon2": (5206, 417),
    "indungeon3": (12619, 968), "indungeon4": (13238, 986),
    "squirrel_quest1": (233, 217),  # frame added 2026-12-01 12:15 (box visible: 233 / 217)
    # dungeon with the "(+100%)" bonus: 6-digit EXP; read by eye from the image: 145191 / 5979
    "dungeon_equip_variant1": (145191, 5979),
    "newacct_lv5_frogs1": (215, 13),
    "th_quest_checks1": (192, 192), "th_strong_popup1": (302, 209), "th_strong_btn1": (226, 206),
    "th_quest_gem_row1": (558, 498),
}

have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")


def _all_frames():
    return {p.stem for p in FRAMES.glob("*.png")} if FRAMES.is_dir() else set()


@pytest.fixture(scope="module")
def library():
    return TemplateLibrary(TEMPLATES)


@pytest.fixture(scope="module")
def frames():
    out = {}
    for p in FRAMES.glob("*.png"):
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            out[p.stem] = img
    return out


@pytest.fixture(scope="module")
def digits():
    return load_digit_templates(DIGITS_DIR)


# ---- real frames ---------------------------------------------------------------------

@have_frames
@pytest.mark.parametrize("name", sorted(TRUTH))
def test_real_frame_reads_exact_exp_and_damage(library, frames, name):
    if name not in frames:
        pytest.skip(f"frame {name} missing")
    r = read_exp_box(frames[name], library)
    assert r is not None
    assert (r.exp_per_min, r.dmg_per_sec) == TRUTH[name]


@have_frames
def test_every_frame_without_the_box_gives_none(library, frames):
    others = sorted(set(frames) - set(TRUTH))
    assert "levelgate1" in others
    bad = {n: read_exp_box(frames[n], library) for n in others}
    bad = {n: r for n, r in bad.items() if r is not None}
    assert not bad, bad


@have_frames
def test_label_threshold_has_a_wide_gap(library, frames):
    hits, others = [], []
    for name, fr in frames.items():
        m = library.find(fr, "exp_label", threshold=0.0)
        score = m.score if m is not None else 0.0
        (hits if name in TRUTH else others).append(score)
    assert hits and others
    assert min(hits) >= 0.6, min(hits)
    assert max(others) <= 0.5, max(others)


# ---- synthetic digits ----------------------------------------------------------------

def paste(digits, text, pitch=13, specks=()):
    """Digit glyphs (template bounding boxes) on a dark band (mask 0/255), one every `pitch` px
    like the game's font (real pitch ~13 px, each glyph centred in its cell)."""
    h, w = 24, 140
    band = np.zeros((h, w), np.uint8)
    x = 6
    for ch in text:
        g = (digits[int(ch)] > 127).astype(np.uint8) * 255
        ys, xs = np.nonzero(g)
        g = g[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        gh, gw = g.shape
        ox = x + (13 - gw) // 2
        region = band[3:3 + gh, ox:ox + gw]
        np.maximum(region, g, out=region)
        x += pitch
    for (sx, sy) in specks:
        band[sy:sy + 2, sx:sx + 2] = 255
    return band


def test_digit_templates_cover_all_ten_digits(digits):
    assert sorted(digits) == list(range(10))
    assert all(t.shape == (18, 14) for t in digits.values())


@pytest.mark.parametrize("value", [0, 7, 65, 119, 5206, 12619, 11111, 10000, 13238, 987654])
def test_synthetic_digits_read_back_exactly(digits, value):
    assert read_number(paste(digits, str(value)), digits) == value


@pytest.mark.parametrize("value", [11111, 10000, 8, 90])
def test_synthetic_digits_tightly_packed_still_exact(digits, value):
    assert read_number(paste(digits, str(value), pitch=12), digits) == value


def test_random_blob_is_rejected(digits):
    band = np.zeros((24, 140), np.uint8)
    band[3:20, 10:21] = 255  # solid block, no digit looks like this
    assert read_number(band, digits) is None
    rng = np.random.default_rng(5)
    noise = (rng.random((24, 140)) > 0.5).astype(np.uint8) * 255
    assert read_number(noise, digits) is None


def test_empty_band_is_none(digits):
    assert read_number(np.zeros((24, 140), np.uint8), digits) is None


def test_two_overlapped_glyphs_are_rejected(digits):
    assert read_number(paste(digits, "26", pitch=6), digits) is None  # blob > 16 px wide
    assert read_number(paste(digits, "26", pitch=9), digits) is None  # touching, one blob


def test_small_specks_near_the_digits_are_ignored(digits):
    band = paste(digits, "5206", specks=[(2, 2), (60, 20), (90, 1), (118, 12)])
    assert read_number(band, digits) == 5206


def test_too_many_digits_is_rejected(digits):
    assert read_number(paste(digits, "1234567"), digits) is None


def test_leading_zero_is_rejected(digits):
    assert read_number(paste(digits, "05"), digits) is None


def test_reading_stops_at_the_first_wide_gap(digits):
    band = paste(digits, "12")
    extra = (digits[3] > 127).astype(np.uint8) * 255
    band[3:21, 100:114] = extra  # a stray glyph far to the right
    assert read_number(band, digits) == 12


def test_exp_label_has_a_spec_and_template():
    from bot.vision.templates import TEMPLATE_SPECS
    assert "exp_label" in TEMPLATE_SPECS
    assert TEMPLATE_SPECS["exp_label"].pre == "white"
    assert (TEMPLATES / "exp_label.png").is_file()


def test_frame_without_label_gives_none(library):
    blank = np.full((900, 1600, 3), (30, 40, 30), np.uint8)
    assert read_exp_box(blank, library) is None


# ---- stabiliser: accept only after two equal readings ---------------------------------

def reading(exp, dmg=0):
    return ExpReading(exp, dmg, Match(0, 0, 1.0))


def test_stabilizer_needs_two_equal_readings():
    s = ExpStabilizer()
    assert s.update(reading(5)).exp_per_min is None
    assert s.update(reading(5)).exp_per_min == 5
    assert s.update(reading(6)).exp_per_min is None  # changed: not yet trusted
    assert s.update(reading(6)).exp_per_min == 6


def test_stabilizer_unsure_reading_breaks_the_streak():
    s = ExpStabilizer()
    s.update(reading(5))
    assert s.update(reading(None)).exp_per_min is None
    assert s.update(reading(5)).exp_per_min is None


def test_stabilizer_none_reading_resets_and_returns_none():
    s = ExpStabilizer()
    s.update(reading(5))
    assert s.update(None) is None
    assert s.update(reading(5)).exp_per_min is None


def test_stabilizer_damage_is_stabilised_independently():
    s = ExpStabilizer()
    s.update(reading(5, 3))
    r = s.update(reading(5, 4))
    assert (r.exp_per_min, r.dmg_per_sec) == (5, None)


# ---- detector wiring -------------------------------------------------------------------

PKG = "com.efun.aerxjhw.sea.ld"


class FakeLibrary:
    def __init__(self, present=()):
        self.present = set(present)

    def find(self, frame, name, threshold=None):
        return Match(100, 100, 0.99) if name in self.present else None


class CountingReader:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def __call__(self, frame, lib):
        self.calls += 1
        return self.result


def detect_n(present, reader, n=2):
    det = Detector(FakeLibrary(present), PKG, guide_finder=lambda f: None, exp_reader=reader)
    frame = np.full((900, 1600, 3), (30, 40, 30), np.uint8)
    return [det.detect(frame, PKG) for _ in range(n)]


@pytest.mark.parametrize("present,state", [
    ({"auto_mode_title"}, State.AUTO_MODE),
    ({"dungeon_timer_label"}, State.IN_DUNGEON),
    ({"hud_caret"}, State.FARMING),
])
def test_detector_reads_exp_box_in_hud_states_and_stabilises(present, state):
    reader = CountingReader(reading(0, 0))
    first, second = detect_n(present, reader)
    assert first.state is state and second.state is state
    assert reader.calls == 2
    assert first.exp is not None and first.exp.exp_per_min is None  # first sighting: unsure
    assert second.exp.exp_per_min == 0 and second.exp.dmg_per_sec == 0


@pytest.mark.parametrize("present", [
    {"revive_title"}, {"map_globe"}, {"quick_use_title", "hud_caret"}, {"dungeon_result_title"},
    set(),
])
def test_detector_does_not_read_exp_box_elsewhere(present):
    reader = CountingReader(reading(0, 0))
    snaps = detect_n(present, reader)
    assert reader.calls == 0
    assert all(s.exp is None for s in snaps)


def test_detector_exp_is_none_when_label_absent():
    snaps = detect_n({"auto_mode_title"}, CountingReader(None))
    assert all(s.exp is None for s in snaps)


def test_snapshot_exp_defaults_to_none():
    assert Snapshot(State.FARMING).exp is None


# ---- policy: wake an idle continuous mode in non-quest modes ----------------------------

class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(mode="level", **kw):
    extra = {"farm_monster": "x"} if mode == "monster" else {}
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, **extra, **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def auto(exp):
    r = None if exp is False else ExpReading(exp, 0 if exp is not None else None,
                                             Match(0, 0, 1.0))
    return Snapshot(State.AUTO_MODE, exp=r)


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


@pytest.mark.parametrize("mode", ["level", "monster"])
def test_farm_idle_auto_mode_wakes_after_n_seconds(mode):
    p, cfg, clock = make(mode, auto_idle_wake_s=30.0)
    assert p.decide(auto(0)) == []
    clock.t = 29
    assert p.decide(auto(0)) == []
    clock.t = 30
    assert taps(p.decide(auto(0))) == [cfg.point("wake_tap")]


def test_exp_above_zero_never_wakes_and_resets_the_timer():
    p, cfg, clock = make(auto_idle_wake_s=30.0)
    p.decide(auto(0))
    clock.t = 20
    assert p.decide(auto(150)) == []
    clock.t = 40
    assert p.decide(auto(0)) == []  # timer restarted at t=40
    clock.t = 69
    assert p.decide(auto(0)) == []
    clock.t = 70
    assert taps(p.decide(auto(0))) == [cfg.point("wake_tap")]


def test_unsure_reading_neither_starts_nor_resets_the_timer():
    p, cfg, clock = make(auto_idle_wake_s=30.0)
    for exp in (None, False):  # unstable value, no box at all
        clock.t += 100
        assert p.decide(auto(exp)) == []
    p, cfg, clock = make(auto_idle_wake_s=30.0)
    p.decide(auto(0))
    clock.t = 10
    assert p.decide(auto(None)) == []
    clock.t = 30
    assert taps(p.decide(auto(0))) == [cfg.point("wake_tap")]  # still counted from t=0


def test_leaving_auto_mode_resets_the_timer():
    p, cfg, clock = make(auto_idle_wake_s=30.0)
    p.decide(auto(0))
    clock.t = 10
    p.decide(Snapshot(State.FARMING))
    clock.t = 35
    assert p.decide(auto(0)) == []  # timer restarts here
    clock.t = 64
    assert p.decide(auto(0)) == []
    clock.t = 65
    assert taps(p.decide(auto(0))) == [cfg.point("wake_tap")]


def test_feature_is_off_by_default():
    p, cfg, clock = make()
    assert cfg.auto_idle_wake_s == 0.0
    p.decide(auto(0))
    clock.t = 100000
    assert p.decide(auto(0)) == []


def test_no_wake_inside_the_dungeon_window():
    p, cfg, clock = make(auto_idle_wake_s=10.0)
    assert p.decide(Snapshot(State.IN_DUNGEON)) == []
    for t in (1, 50, 200):
        clock.t = t
        assert p.decide(auto(0)) == []


def test_wake_resets_timer_so_it_does_not_tap_every_poll():
    p, cfg, clock = make(auto_idle_wake_s=10.0)
    p.decide(auto(0))
    clock.t = 10
    assert taps(p.decide(auto(0)))
    clock.t = 11
    assert p.decide(auto(0)) == []


# ---- config ----------------------------------------------------------------------------

MINIMAL = "ldplayer_path: 'D:\\LD'\nmode: level\n"


def write(tmp_path, text):
    p = tmp_path / "bot.yaml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_config_auto_idle_wake_default_and_value(tmp_path):
    assert load_config(write(tmp_path, MINIMAL)).auto_idle_wake_s == 0.0
    cfg = load_config(write(tmp_path, MINIMAL + "auto_idle_wake_s: 45\n"))
    assert cfg.auto_idle_wake_s == 45.0


def test_config_auto_idle_wake_validated(tmp_path):
    with pytest.raises(ConfigError, match="auto_idle_wake_s"):
        load_config(write(tmp_path, MINIMAL + "auto_idle_wake_s: -1\n"))
    with pytest.raises(ConfigError, match="auto_idle_wake_s"):
        load_config(write(tmp_path, MINIMAL + "auto_idle_wake_s: soon\n"))
