"""Disconnect handling (D30): the "หลุดจากการเชื่อมต่อ" dialog and the maintenance strip (-406).

The bot taps ONLY the "ยืนยัน" position its template matched in that very frame: never a remembered
point, never "กลับไปที่ล็อกอิน", never the stacked quick-use popup's "ใช้". The -406 strip means
maintenance: wait and re-confirm now and then, never restart. Real-frame tests skip when
tests/frames is absent."""
import random
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.states.detector import PRIORITY, Detector
from bot.states.policy import Policy
from bot.states.types import (Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Tap,
                              Wait)
from bot.vision.templates import TEMPLATE_SPECS, Match, TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"
PKG = "com.efun.aerxjhw.sea.ld"

have_frames = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")

TITLE, CONFIRM, MAINT = "disconnect_title", "disconnect_confirm", "disconnect_maint_406"
NAMES = (TITLE, CONFIRM, MAINT)
DC_FRAMES = ("disconnected1", "disconnected_maint1", "disconnected_wait1")
# template -> the only frames showing it (the strip appears after the first confirm and fades
# again within ~10 s: disconnected_wait1 was taken 10 s after the tap and shows the dialog without it)
HITS = {TITLE: set(DC_FRAMES), CONFIRM: set(DC_FRAMES), MAINT: {"disconnected_maint1"}}
# the 'ยืนยัน' button of the dialog, reference coordinates
BUTTON_BOX = (850, 590, 1045, 648)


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
def scores(library, frames):
    return {n: {f: (lambda m: m.score if m else -1.0)(library.find(img, n, threshold=-1.0))
                for f, img in frames.items()} for n in NAMES}


def fresh(library):
    return Detector(library, PKG)


# ---- templates on real frames --------------------------------------------------------------

def test_templates_and_specs_exist():
    for n in NAMES:
        assert n in TEMPLATE_SPECS, n
        assert (TEMPLATES / f"{n}.png").is_file(), n
    assert TEMPLATE_SPECS[TITLE].roi == (560, 225, 1040, 285)
    assert TEMPLATE_SPECS[TITLE].pre == "white"
    assert TEMPLATE_SPECS[CONFIRM].roi == (840, 585, 1060, 655)
    assert TEMPLATE_SPECS[CONFIRM].pre == "white"
    assert TEMPLATE_SPECS[MAINT].roi == (560, 325, 1040, 370)
    assert TEMPLATE_SPECS[MAINT].pre == "white_dim"


@have_frames
@pytest.mark.parametrize("name", NAMES)
def test_template_found_only_in_the_frames_that_show_it(library, frames, name):
    for frame, img in frames.items():
        m = library.find(img, name)
        if frame in HITS[name]:
            assert m is not None, f"{name} missing in {frame}"
        else:
            assert m is None, f"{name} false positive in {frame}: {m.score:.3f}"


@have_frames
@pytest.mark.parametrize("name", NAMES)
def test_score_gap_is_wide(scores, name):
    hit = min(scores[name][f] for f in HITS[name])
    other = max(s for f, s in scores[name].items() if f not in HITS[name])
    thr = TEMPLATE_SPECS[name].threshold
    assert other < thr <= hit, (name, other, thr, hit)
    assert hit - other >= 0.15, (name, hit, other)


@have_frames
@pytest.mark.parametrize("frame", DC_FRAMES)
def test_the_three_disconnect_frames_are_disconnected_with_the_confirm_match(
        library, frames, frame):
    s = fresh(library).detect(frames[frame], PKG)
    assert s.state is State.DISCONNECTED, (frame, s.state)
    assert TITLE in s.matches and CONFIRM in s.matches
    c = s.matches[CONFIRM]
    x0, y0, x1, y1 = BUTTON_BOX
    assert x0 <= c.x <= x1 and y0 <= c.y <= y1, c  # inside the 'ยืนยัน' button
    assert not (600 <= c.x <= 700), "must not be the login button"
    assert (MAINT in s.matches) == (frame == "disconnected_maint1"), frame


@have_frames
def test_no_other_frame_becomes_disconnected(library, frames):
    for name, img in frames.items():
        if name not in DC_FRAMES:
            assert fresh(library).detect(img, PKG).state is not State.DISCONNECTED, name


@have_frames
def test_disconnect_templates_never_appear_in_other_states_matches(library, frames):
    for name, img in frames.items():
        s = fresh(library).detect(img, PKG)
        if s.state is not State.DISCONNECTED:
            assert not set(NAMES) & set(s.matches), name


# ---- detector priority (fake library) ------------------------------------------------------

class FakeLibrary:
    def __init__(self, present=()):
        self.present = set(present)

    def find(self, frame, name, threshold=None):
        return Match(100, 100, 0.99) if name in self.present else None


BLANK = np.full((900, 1600, 3), (30, 40, 30), np.uint8)


def detect(present, guide=False):
    det = Detector(FakeLibrary(present), PKG,
                   guide_finder=(lambda f: Match(5, 5, 1.0)) if guide else (lambda f: None),
                   exp_reader=lambda f, lib: None)
    return det.detect(BLANK, PKG)


def test_title_is_the_first_priority_entry():
    assert PRIORITY[0] == (TITLE, State.DISCONNECTED)
    names = [n for n, _ in PRIORITY]
    assert CONFIRM not in names and MAINT not in names  # extras never decide a state


@pytest.mark.parametrize("other", [n for n, _ in PRIORITY if n != TITLE])
def test_disconnect_title_outranks_every_other_cue(other):
    assert detect({TITLE, other}, guide=True).state is State.DISCONNECTED


def test_confirm_and_strip_are_collected_only_in_a_disconnected_state():
    s = detect({TITLE, CONFIRM, MAINT})
    assert s.state is State.DISCONNECTED
    assert {CONFIRM, MAINT} <= set(s.matches)
    s = detect({TITLE, CONFIRM})
    assert CONFIRM in s.matches and MAINT not in s.matches
    # the quick-use popup stacked alone (its own buttons) can never make a DISCONNECTED
    s = detect({"quick_use_title", CONFIRM, MAINT})
    assert s.state is State.POPUP_QUICKUSE
    assert CONFIRM not in s.matches and MAINT not in s.matches
    s = detect({CONFIRM, MAINT, "hud_caret"})
    assert s.state is State.FARMING and not set(NAMES) & set(s.matches)


# ---- policy helpers ----------------------------------------------------------------------------

class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(**kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level", **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


CONFIRM_XY = (914, 620)  # where the 'ยืนยัน' glyph template matched in disconnected1
LOGIN_XY = (653, 618)
USE_XY = (1233, 655)  # the stacked quick-use popup's 'ใช้'


def dc(confirm=CONFIRM_XY, strip=False, quickuse=False):
    m = {TITLE: Match(800, 255, 0.99)}
    if confirm is not None:
        m[CONFIRM] = Match(confirm[0], confirm[1], 0.99)
    if strip:
        m[MAINT] = Match(943, 347, 0.99)
    if quickuse:
        m["quick_use_title"] = Match(1233, 465, 0.99)
        m["quickuse_close"] = Match(1355, 424, 0.99)
    return Snapshot(State.DISCONNECTED, matches=m)


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def captures(actions):
    return [a.reason for a in actions if isinstance(a, Capture)]


def halted(actions):
    return any(isinstance(a, Halt) for a in actions)


def restarted(actions):
    return any(isinstance(a, StopApp) for a in actions)


def waits(actions):
    return [a.seconds for a in actions if isinstance(a, Wait)]


def step(p, clock, t, snap):
    clock.t = t
    return p.decide(snap)


# ---- policy: confirm -------------------------------------------------------------------------

def test_episode_start_captures_and_taps_the_matched_confirm_then_waits():
    p, cfg, clock = make()
    a = step(p, clock, 0, dc())
    assert captures(a) == ["disconnected"]
    assert taps(a) == [CONFIRM_XY]
    assert [x.label for x in a if isinstance(x, Tap)] == ["disconnect_confirm"]
    assert waits(a) == [cfg.disconnect_confirm_wait_s] == [2.5]
    assert not restarted(a) and not halted(a)


def test_the_tap_follows_the_matched_position_not_a_remembered_point():
    p, _, clock = make()
    assert taps(step(p, clock, 0, dc(confirm=(905, 612)))) == [(905, 612)]


def test_capture_disconnected_only_once_per_episode():
    p, _, clock = make()
    step(p, clock, 0, dc())
    assert "disconnected" not in captures(step(p, clock, 10, dc()))


def test_no_confirm_match_means_no_tap_and_no_immediate_restart():
    p, cfg, clock = make()
    a = step(p, clock, 0, dc(confirm=None))
    assert captures(a) == ["disconnected"] and not taps(a) and not restarted(a)
    for t in range(5, int(cfg.disconnect_no_button_s), 5):
        a = step(p, clock, t, dc(confirm=None))
        assert not taps(a) and not restarted(a) and not halted(a), t


def test_no_confirm_for_disconnect_no_button_s_restarts_through_the_normal_path():
    p, cfg, clock = make(restart_free_count=2)
    step(p, clock, 0, dc(confirm=None))
    a = step(p, clock, cfg.disconnect_no_button_s, dc(confirm=None))
    assert restarted(a) and not taps(a)
    assert [type(x).__name__ for x in a if not isinstance(x, Capture)] == [
        "StopApp", "Wait", "StartApp", "Wait"]


def test_the_no_button_timer_restarts_when_the_button_shows_up():
    p, cfg, clock = make()
    step(p, clock, 0, dc(confirm=None))
    step(p, clock, 50, dc())  # button seen: tapped, timer cleared
    a = step(p, clock, cfg.disconnect_no_button_s + 5, dc(confirm=None))
    assert not restarted(a)


# ---- policy: no strip -------------------------------------------------------------------------

def test_no_strip_confirms_max_times_then_restarts():
    p, cfg, clock = make()
    assert cfg.disconnect_max_confirms == 3
    for i in range(3):  # taps no closer than disconnect_retap_s (12) apart
        a = step(p, clock, i * 12, dc())
        assert taps(a) == [CONFIRM_XY] and not restarted(a), i
    a = step(p, clock, 36, dc())
    assert restarted(a) and not taps(a)
    assert not halted(a)


def test_after_a_restart_the_confirm_count_starts_again():
    p, _, clock = make()
    for i in range(3):
        step(p, clock, i * 12, dc())
    step(p, clock, 36, dc())  # restart
    step(p, clock, 60, Snapshot(State.LOGIN_ENTER))
    a = step(p, clock, 100, dc())
    assert taps(a) == [CONFIRM_XY] and "disconnected" not in captures(a)


def test_restart_streak_continues_when_the_dialog_returns():
    p, _, clock = make(recovery_give_up_s=3600.0)
    for i in range(3):
        step(p, clock, i * 12, dc())
    assert restarted(step(p, clock, 36, dc()))  # streak starts at t=0
    step(p, clock, 60, Snapshot(State.CHAR_SELECT))
    for i in range(3):
        step(p, clock, 3500 + i * 12, dc())
    a = step(p, clock, 3600, dc())  # restart again: >= give-up since t=0
    assert "recovery_gave_up" in captures(a) and halted(a) and not restarted(a)


def test_login_and_char_select_are_handled_as_before_after_a_restart():
    p, cfg, clock = make()
    assert taps(step(p, clock, 0, Snapshot(State.LOGIN_ENTER))) == [cfg.point("enter_game")]
    assert taps(step(p, clock, 10, Snapshot(State.CHAR_SELECT))) == [cfg.point("char_enter")]


# ---- policy: -406 maintenance -------------------------------------------------------------------

def test_strip_never_restarts_and_retaps_only_after_retry_s():
    p, cfg, clock = make()
    assert cfg.disconnect_maint_retry_s == 300.0
    tapped = []
    for t in range(0, 1300, 10):
        a = step(p, clock, t, dc(strip=t > 0))  # the strip shows after the first confirm
        assert not restarted(a) and not halted(a), t
        if taps(a):
            assert taps(a) == [CONFIRM_XY]
            assert waits(a) == [cfg.disconnect_confirm_wait_s]
            tapped.append(t)
    assert tapped == [0, 300, 600, 900, 1200]


def test_between_maintenance_taps_the_policy_returns_nothing():
    p, _, clock = make()
    step(p, clock, 0, dc())
    step(p, clock, 10, dc(strip=True))  # first sighting: only a Capture
    for t in (20, 100, 299):
        assert step(p, clock, t, dc(strip=True)) == [], t
    assert taps(step(p, clock, 301, dc(strip=True))) == [CONFIRM_XY]


def test_first_strip_sighting_captures_maintenance_once():
    p, _, clock = make()
    step(p, clock, 0, dc())
    a = step(p, clock, 10, dc(strip=True))
    assert captures(a) == ["maintenance_406"]
    assert "maintenance_406" not in captures(step(p, clock, 20, dc(strip=True)))
    assert "maintenance_406" not in captures(step(p, clock, 310, dc(strip=True)))


def test_the_strip_fades_after_a_few_seconds_but_the_episode_stays_maintenance():
    """disconnected_wait1 (10 s after the tap) shows the dialog without the strip: that must not
    turn into a restart or a quick re-tap."""
    p, cfg, clock = make()
    step(p, clock, 0, dc())
    step(p, clock, 10, dc(strip=True))
    for t in (20, 40, 100, 250):
        a = step(p, clock, t, dc())  # strip gone again
        assert not taps(a) and not restarted(a) and not halted(a), t
    assert taps(step(p, clock, 300, dc())) == [CONFIRM_XY]
    for i in range(10):  # never a restart however many no-strip polls follow
        assert not restarted(step(p, clock, 301 + i * 400, dc(confirm=None)))


def test_strip_without_a_confirm_match_taps_nothing_and_never_restarts():
    p, _, clock = make()
    step(p, clock, 0, dc())
    for t in (10, 400, 800, 5000):
        a = step(p, clock, t, dc(confirm=None, strip=True))
        assert not taps(a) and not restarted(a), t


def test_strip_gives_up_after_recovery_give_up_s():
    p, cfg, clock = make()
    step(p, clock, 0, dc())
    step(p, clock, 10, dc(strip=True))
    a = step(p, clock, cfg.recovery_give_up_s - 1, dc(strip=True))
    assert not halted(a)
    a = step(p, clock, cfg.recovery_give_up_s, dc(strip=True))
    assert halted(a) and "recovery_gave_up" in captures(a)
    assert not taps(a) and not restarted(a)


def test_failing_since_is_set_by_the_first_disconnect_poll():
    p, _, clock = make(recovery_give_up_s=3600.0)
    step(p, clock, 100, dc())  # streak starts here, no restart involved
    step(p, clock, 110, dc(strip=True))
    assert not halted(step(p, clock, 3699, dc(strip=True)))
    assert halted(step(p, clock, 3700, dc(strip=True)))


# ---- policy: back online -----------------------------------------------------------------------

@pytest.mark.parametrize("healthy", [State.FARMING, State.AUTO_MODE])
def test_back_online_resets_taps_streak_and_captured_flags(healthy):
    p, _, clock = make(recovery_give_up_s=3600.0)
    for i in range(2):
        step(p, clock, i * 12, dc())
    step(p, clock, 24, dc(strip=True))
    step(p, clock, 30, Snapshot(healthy))
    # a new episode much later: captured again, 3 fresh confirms, a fresh streak, no retry wait
    a = step(p, clock, 5000, dc())
    assert captures(a) == ["disconnected"] and taps(a) == [CONFIRM_XY]
    for i in (1, 2):
        assert taps(step(p, clock, 5000 + i * 12, dc())) == [CONFIRM_XY]
    assert restarted(step(p, clock, 5036, dc()))
    a = step(p, clock, 5048, dc(strip=True))
    assert captures(a) == ["maintenance_406"]


def test_back_online_also_clears_the_restart_streak_in_quest_mode_auto_mode():
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="quest", recovery_give_up_s=3600.0)
    clock = Clock()
    p = Policy(cfg, clock)
    step(p, clock, 0, dc())
    step(p, clock, 1, Snapshot(State.AUTO_MODE))
    step(p, clock, 4000, dc())
    assert not halted(step(p, clock, 4001, dc(strip=True)))


# ---- policy: never taps anything but the matched confirm ----------------------------------------

def test_never_taps_login_or_use_even_with_the_quick_use_popup_stacked():
    p, _, clock = make()
    for t in range(0, 2000, 10):
        a = step(p, clock, t, dc(quickuse=True, strip=t % 700 > 300))
        for xy in taps(a):
            assert xy == CONFIRM_XY and xy not in (LOGIN_XY, USE_XY, (1355, 424))


def test_property_every_disconnect_tap_equals_the_matched_confirm_position():
    rnd = random.Random(30)
    p, cfg, clock = make()
    forbidden = {cfg.point("quickuse_close"), cfg.point("quit_cancel"), LOGIN_XY, USE_XY}
    t = 0.0
    n_taps = 0
    for _ in range(4000):
        t += rnd.choice([1, 5, 10, 30, 120, 400])
        confirm = None if rnd.random() < 0.3 else (rnd.randint(850, 1040), rnd.randint(595, 645))
        snap = dc(confirm=confirm, strip=rnd.random() < 0.4, quickuse=rnd.random() < 0.5)
        if rnd.random() < 0.05:
            snap = Snapshot(rnd.choice([State.LOGIN_ENTER, State.CHAR_SELECT, State.LOADING,
                                        State.NOT_RUNNING, State.UNKNOWN]))
            step(p, clock, t, snap)
            continue
        if rnd.random() < 0.02:
            step(p, clock, t, Snapshot(State.FARMING))
            continue
        a = step(p, clock, t, snap)
        for xy in taps(a):
            n_taps += 1
            assert confirm is not None and xy == confirm, (xy, confirm)
            assert xy not in forbidden
        assert not any(isinstance(x, Back) for x in a)
    assert n_taps > 50


def test_disconnected_never_taps_a_ui_point_even_when_every_point_is_overridden():
    pts = {"quit_cancel": (653, 618), "quickuse_close": (1355, 424), "load_retry": (940, 618)}
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level", points=pts)
    clock = Clock()
    p = Policy(cfg, clock)
    for t in range(0, 800, 10):
        for xy in taps(step(p, clock, t, dc(confirm=None))):
            raise AssertionError(f"tapped {xy} with no confirm match")


# ---- config ------------------------------------------------------------------------------------

def test_config_defaults():
    cfg = BotConfig(ldplayer_path=r"D:\LD")
    assert cfg.disconnect_confirm_wait_s == 2.5
    assert cfg.disconnect_retap_s == 12.0
    assert cfg.disconnect_max_confirms == 3
    assert cfg.disconnect_maint_retry_s == 300.0
    assert cfg.disconnect_no_button_s == 60.0


def write_cfg(tmp_path, extra):
    p = tmp_path / "bot.yaml"
    p.write_text("ldplayer_path: 'D:\\LD'\nmode: level\n" + textwrap.dedent(extra),
                 encoding="utf-8")
    return p


def test_config_loads_valid_values(tmp_path):
    cfg = load_config(write_cfg(tmp_path, """\
        disconnect_confirm_wait_s: 5
        disconnect_max_confirms: 2
        disconnect_maint_retry_s: 30
        disconnect_no_button_s: 20.5
        """))
    assert cfg.disconnect_confirm_wait_s == 5.0 and isinstance(cfg.disconnect_confirm_wait_s, float)
    assert cfg.disconnect_max_confirms == 2
    assert cfg.disconnect_maint_retry_s == 30.0
    assert cfg.disconnect_no_button_s == 20.5


@pytest.mark.parametrize("key,bad", [
    ("disconnect_confirm_wait_s", "0"), ("disconnect_confirm_wait_s", "-1"),
    ("disconnect_confirm_wait_s", "'x'"),
    ("disconnect_max_confirms", "0"), ("disconnect_max_confirms", "1.5"),
    ("disconnect_max_confirms", "true"),
    ("disconnect_maint_retry_s", "29"), ("disconnect_maint_retry_s", "0"),
    ("disconnect_no_button_s", "0"), ("disconnect_no_button_s", "-5"),
])
def test_config_rejects_bad_values(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write_cfg(tmp_path, f"{key}: {bad}\n"))


def test_example_config_documents_the_keys():
    text = (ROOT / "config" / "bot.example.yaml").read_text(encoding="utf-8")
    for key in ("disconnect_confirm_wait_s", "disconnect_max_confirms",
                "disconnect_maint_retry_s", "disconnect_no_button_s"):
        assert f"# {key}:" in text, key


# ---- D32: re-poll shortly after the tap (the -406 strip is visible ~10 s after it) ---------------

def test_repoll_after_the_confirm_tap_returns_only_captures_until_disconnect_retap_s():
    p, cfg, clock = make()
    assert cfg.disconnect_retap_s == 12.0 and cfg.disconnect_confirm_wait_s < cfg.disconnect_retap_s
    a = step(p, clock, 0, dc())
    assert taps(a) == [CONFIRM_XY] and waits(a) == [2.5]
    for t in (2.5, 5.0, 7.5, 10.0, 11.9):
        a = step(p, clock, t, dc())
        assert not taps(a) and not waits(a) and not restarted(a) and not halted(a), t
        assert not any(isinstance(x, Back) for x in a)
    assert taps(step(p, clock, 12.0, dc())) == [CONFIRM_XY]


def test_the_strip_seen_at_a_repoll_sets_maintenance_and_stops_the_retaps():
    p, _, clock = make()
    step(p, clock, 0, dc())
    a = step(p, clock, 2.5, dc())
    assert a == []
    a = step(p, clock, 10.0, dc(strip=True))  # the strip shows ~10 s after the tap
    assert captures(a) == ["maintenance_406"] and not taps(a)
    for t in (12.5, 15.0, 40.0, 299.0):  # maintenance: no 12 s re-tap any more
        assert step(p, clock, t, dc()) == [], t
    assert taps(step(p, clock, 301.0, dc())) == [CONFIRM_XY]


def test_repoll_gate_does_not_delay_the_first_tap_or_a_missing_button():
    p, _, clock = make()
    assert taps(step(p, clock, 0, dc())) == [CONFIRM_XY]
    # the gate only holds back a RE-tap; the confirm cap still ends in a restart
    for t in (12, 24):
        assert taps(step(p, clock, t, dc())) == [CONFIRM_XY]
    assert restarted(step(p, clock, 36, dc()))
