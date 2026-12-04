from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.states.detector import Detector
from bot.states.types import State
from bot.vision.bars import BARS
from bot.vision.templates import Match, TemplateLibrary

PKG = "com.efun.aerxjhw.sea.ld"


class FakeLibrary:
    def __init__(self, present=()):
        self.present = set(present)

    def find(self, frame, name, threshold=None):
        return Match(100, 100, 0.99) if name in self.present else None


def blank():
    return np.full((900, 1600, 3), (30, 40, 30), np.uint8)


def detect(present, app=PKG, frame=None, guide=None):
    finder = (lambda f: Match(1349, 537, 0.8)) if guide else (lambda f: None)
    return Detector(FakeLibrary(present), PKG, guide_finder=finder).detect(
        blank() if frame is None else frame, app)


@pytest.mark.parametrize("present,expected", [
    ({"revive_title"}, State.DEAD),
    ({"announcement_title"}, State.ANNOUNCEMENT),
    ({"announcement_title_en"}, State.ANNOUNCEMENT),
    ({"announcement_title_en", "login_icons"}, State.ANNOUNCEMENT),  # English notice over login
    ({"login_icons"}, State.LOGIN_ENTER),
    ({"char_select_header"}, State.CHAR_SELECT),
    ({"char_select_header_en"}, State.CHAR_SELECT),
    ({"char_create_header_en"}, State.CHAR_CREATE),
    ({"char_customize_header_en"}, State.CHAR_CUSTOMIZE),
    ({"char_name_title_en"}, State.CHAR_NAME),
    ({"char_name_title_en", "char_customize_header_en"}, State.CHAR_NAME),  # dialog over the page
    ({"char_select_header_en", "menu_back_arrow"}, State.CHAR_SELECT),
    ({"quick_use_title"}, State.POPUP_QUICKUSE),
    ({"map_globe"}, State.MAP_OPEN),
    ({"cutscene_skip"}, State.CUTSCENE),
    ({"auto_mode_title"}, State.AUTO_MODE),
    ({"faction_choice"}, State.CHOICE_REQUIRED),
    ({"mount_choice_button"}, State.MOUNT_CHOICE),
    ({"event_popup_close"}, State.EVENT_POPUP),
    ({"tap_to_continue_text"}, State.TAP_TO_CONTINUE),
    ({"quit_confirm_text"}, State.QUIT_CONFIRM),
    ({"jigsaw_instruction"}, State.JIGSAW),
    ({"menu_back_arrow"}, State.MENU_SCREEN),
    ({"loading_gate_art"}, State.LOADING),
    ({"quest_follow_button"}, State.QUEST_DETAIL),
    ({"boss_challenge_row"}, State.BOSS_PROMPT),
    ({"hud_caret"}, State.FARMING),
    ({"dungeon_result_title"}, State.DUNGEON_RESULT),
    ({"dungeon_page_title"}, State.DUNGEON_PAGE),
    ({"dungeon_timer_label"}, State.IN_DUNGEON),
])
def test_single_template_maps_to_state(present, expected):
    assert detect(present).state is expected


@pytest.mark.parametrize("present,expected", [
    # the death dialog sits on top of everything else
    ({"revive_title", "quick_use_title", "hud_caret", "map_globe"}, State.DEAD),
    # announcement is drawn over the login screen, so login icons are also visible
    ({"announcement_title", "login_icons"}, State.ANNOUNCEMENT),
    # a popup hides the fact that the HUD is visible behind it
    ({"quick_use_title", "hud_caret"}, State.POPUP_QUICKUSE),
    ({"map_globe", "hud_caret"}, State.MAP_OPEN),
    ({"cutscene_skip", "hud_caret"}, State.CUTSCENE),
    # "continuous mode" dims the whole HUD and sits over popups; it must not be tapped away
    ({"auto_mode_title", "quick_use_title", "hud_caret"}, State.AUTO_MODE),
    ({"revive_title", "auto_mode_title"}, State.DEAD),
    # a permanent choice must win over everything except death, so it is never tapped through
    ({"faction_choice", "quest_follow_button", "cutscene_skip", "hud_caret"}, State.CHOICE_REQUIRED),
    ({"revive_title", "faction_choice"}, State.DEAD),
    ({"quest_follow_button", "hud_caret"}, State.QUEST_DETAIL),
    # the gate art is also the login screen's background: login must win
    ({"login_icons", "loading_gate_art"}, State.LOGIN_ENTER),
    ({"event_popup_close", "hud_caret"}, State.EVENT_POPUP),
    # the quit dialog appears over everything (incl. guide bubbles and menus) and must win
    ({"quit_confirm_text", "hud_caret"}, State.QUIT_CONFIRM),
    ({"revive_title", "quit_confirm_text"}, State.DEAD),
    # the jigsaw screen also has the menu back arrow: it must not be closed as a plain menu
    ({"jigsaw_instruction", "menu_back_arrow"}, State.JIGSAW),
    # the character-select screen has the same back arrow as menus: it must win
    ({"char_select_header", "menu_back_arrow"}, State.CHAR_SELECT),
    ({"boss_challenge_row", "cutscene_skip"}, State.BOSS_PROMPT),
    # in the dungeon the "ออก" button sits in the cutscene-skip ROI: must never read as CUTSCENE
    ({"dungeon_timer_label", "cutscene_skip", "hud_caret"}, State.IN_DUNGEON),
    ({"dungeon_timer_label", "menu_back_arrow", "event_popup_close", "map_globe"}, State.IN_DUNGEON),
    ({"dungeon_result_title", "dungeon_timer_label", "cutscene_skip"}, State.DUNGEON_RESULT),
    ({"dungeon_result_title", "event_popup_close", "guide_bubble"}, State.DUNGEON_RESULT),
    ({"dungeon_page_title", "menu_back_arrow", "cutscene_skip", "event_popup_close"}, State.DUNGEON_PAGE),
    ({"jigsaw_instruction", "dungeon_timer_label"}, State.JIGSAW),
    ({"dungeon_timer_label", "auto_mode_title"}, State.IN_DUNGEON),
    ({"dungeon_page_title", "quest_follow_button"}, State.DUNGEON_PAGE),
])
def test_priority_when_several_templates_match(present, expected):
    assert detect(present).state is expected


def test_uniform_frame_is_loading_not_unknown():
    assert detect(set()).state is State.LOADING  # blank() is a flat colour


def test_textured_frame_without_known_templates_is_unknown():
    rng = np.random.default_rng(3)
    noisy = rng.integers(0, 255, (900, 1600, 3), dtype=np.uint8)
    assert detect(set(), frame=noisy).state is State.UNKNOWN


def test_other_app_in_foreground_means_not_running():
    snap = detect({"hud_caret"}, app="com.ldmnq.launcher3")
    assert snap.state is State.NOT_RUNNING
    assert snap.app == "com.ldmnq.launcher3"


def test_unknown_focus_falls_back_to_what_the_screen_shows():
    # focus can be momentarily null during transitions; do not restart the game for that
    assert detect({"hud_caret"}, app=None).state is State.FARMING


def test_bars_are_read_only_when_hud_is_meaningful():
    frame = blank()
    b = BARS["hp"]
    frame[b.y0:b.y1 + 1, b.x0:b.x0 + 122] = (55, 55, 185)  # ~50% hp
    snap = detect({"hud_caret"}, frame=frame)
    assert snap.hp == pytest.approx(0.5, abs=0.02)
    assert snap.mp == pytest.approx(0.0, abs=0.02)
    dead = detect({"revive_title", "hud_caret"}, frame=frame)
    assert dead.hp is None and dead.mp is None  # HUD is red-tinted while dead


def test_matches_are_exposed_for_handlers():
    snap = detect({"quick_use_title"})
    assert snap.matches["quick_use_title"].x == 100


# ---- real frames (local only) ---------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"

EXPECTED_STATE = {
    "r2": State.ANNOUNCEMENT, "r3": State.LOGIN_ENTER, "r4": State.CHAR_SELECT,
    "r5": State.DEAD, "dead1": State.DEAD, "m2": State.DEAD,
    "r6": State.POPUP_QUICKUSE, "s5": State.POPUP_QUICKUSE, "s6": State.POPUP_QUICKUSE,
    "g3": State.FARMING,
    "m1": State.MAP_OPEN, "w2": State.MAP_OPEN, "g1": State.MAP_OPEN,
    "now": State.CUTSCENE, "now2": State.CUTSCENE, "pz1": State.CUTSCENE,
    "white": State.LOADING, "flat2": State.LOADING,
    "auto1": State.AUTO_MODE, "cut2": State.CUTSCENE,
    "q0": State.QUEST_DETAIL, "q2": State.BOSS_PROMPT, "mk1": State.CHOICE_REQUIRED,
    "q1": State.CUTSCENE, "q3": State.FARMING, "mount1": State.MOUNT_CHOICE,
    "event1": State.EVENT_POPUP, "load1": State.LOADING,
    "quit1": State.QUIT_CONFIRM, "loadfail1": State.LOAD_FAILED, "skill0": State.GUIDE_HINT, "mk2": State.GUIDE_HINT,
    "mk5": State.GUIDE_HINT, "jigsaw1": State.JIGSAW, "tap1": State.TAP_TO_CONTINUE, "menu1": State.EQUIP_OFFER,
    "quicklevel1": State.EVENT_POPUP, "dungeon_page1": State.DUNGEON_PAGE,
    "dungeon_result1": State.DUNGEON_RESULT, "indungeon1": State.IN_DUNGEON,
    "en_notice1": State.ANNOUNCEMENT, "en_charselect1": State.CHAR_SELECT,
    "en_charselect_cap1": State.CHAR_SELECT, "en_charcreate1": State.CHAR_CREATE,
    "en_customize1": State.CHAR_CUSTOMIZE, "en_namedlg1": State.CHAR_NAME,
    "indungeon2": State.IN_DUNGEON, "indungeon3": State.IN_DUNGEON, "indungeon4": State.IN_DUNGEON,
}


@pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")
@pytest.mark.parametrize("name", sorted(EXPECTED_STATE))
def test_real_frame_state(name):
    path = FRAMES / f"{name}.png"
    if not path.exists():
        pytest.skip(f"frame {name} missing")
    frame = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    det = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG)
    assert det.detect(frame, PKG).state is EXPECTED_STATE[name]


@pytest.mark.parametrize("present,expected", [
    (set(), State.GUIDE_HINT),                       # bubble alone (flat blank frame)
    ({"hud_caret"}, State.GUIDE_HINT),               # bubble over the plain HUD
    ({"menu_back_arrow"}, State.GUIDE_HINT),         # bubble inside a menu beats closing it
    ({"quick_use_title"}, State.POPUP_QUICKUSE),     # popups on top are dismissed first
    ({"cutscene_skip"}, State.CUTSCENE),
    ({"jigsaw_instruction"}, State.JIGSAW),
    ({"revive_title"}, State.DEAD),
])
def test_guide_bubble_priority(present, expected):
    assert detect(present, guide=True).state is expected


def test_load_failed_dialog_outranks_the_loading_gate_art_and_announcement():
    assert detect({"load_fail_text"}).state is State.LOAD_FAILED
    assert detect({"load_fail_text", "loading_gate_art"}).state is State.LOAD_FAILED
    assert detect({"load_fail_text", "announcement_title", "login_icons"}).state is State.LOAD_FAILED
    assert detect({"revive_title", "load_fail_text"}).state is State.DEAD
    assert detect({"quit_confirm_text", "load_fail_text"}).state is State.QUIT_CONFIRM


def test_guide_bubble_position_is_exposed():
    snap = detect({"hud_caret"}, guide=True)
    assert (snap.matches["guide_bubble"].x, snap.matches["guide_bubble"].y) == (1349, 537)


def test_guide_state_also_reports_which_known_bubble_text_is_showing():
    snap = detect({"guide_skills_text"}, guide=True)
    assert snap.state is State.GUIDE_HINT
    assert "guide_skills_text" in snap.matches and "guide_bubble" in snap.matches
    assert "guide_skills_text" not in detect({"hud_caret"}, guide=True).matches


@pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")
@pytest.mark.parametrize("name", ["quicklevel1", "event1"])
def test_event_popup_exposes_the_go_button_position(name):
    path = FRAMES / f"{name}.png"
    if not path.exists():
        pytest.skip(f"frame {name} missing")
    frame = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    snap = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(frame, PKG)
    assert snap.state is State.EVENT_POPUP
    go = snap.matches.get("event_go_button")
    assert go is not None and abs(go.x - 1262) <= 15 and abs(go.y - 355) <= 15


@pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")
@pytest.mark.parametrize("name", ["levelgate1", "field_lv20", "event1", "auto1", "q3", "g3"])
def test_ordinary_frames_never_read_as_dungeon_states(name):
    path = FRAMES / f"{name}.png"
    if not path.exists():
        pytest.skip(f"frame {name} missing")
    frame = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    state = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(frame, PKG).state
    assert state not in (State.IN_DUNGEON, State.DUNGEON_PAGE, State.DUNGEON_RESULT)


@pytest.mark.parametrize("name", ["s3", "s4", "s5", "s6", "r6", "d1", "market_buy1"])
def test_quickuse_popup_exposes_its_use_button(name):
    import os
    import cv2
    path = f"tests/frames/{name}.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    img = cv2.imread(path)
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        img, "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "POPUP_QUICKUSE"
    m = snap.matches["quickuse_use_button"]
    assert abs(m.x - 1235) <= 3 and abs(m.y - 656) <= 3


def test_use_button_is_not_looked_up_outside_the_quickuse_popup():
    import os
    import cv2
    if not os.path.exists("tests/frames/disconnected1.png"):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread("tests/frames/disconnected1.png"), "com.efun.aerxjhw.sea.ld")
    assert "quickuse_use_button" not in snap.matches


def test_black_screen_with_one_line_of_text_is_waited_out_not_unknown():
    frame = np.zeros((900, 1600, 3), dtype=np.uint8)
    frame[380:400, 360:1240] = 255  # a caption line
    assert detect(set(), frame=frame).state is State.LOADING


def test_real_black_caption_frame_is_loading():
    import os
    import cv2
    path = "tests/frames/th_black_caption1.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    assert detect(set(), frame=cv2.imread(path)).state is State.LOADING


@pytest.mark.parametrize("name", ["th_faction1", "mk1"])
def test_faction_screen_exposes_the_fate_button(name):
    import os
    import cv2
    path = f"tests/frames/{name}.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread(path), "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "CHOICE_REQUIRED"
    m = snap.matches["faction_fate_button"]
    assert abs(m.x - 800) <= 10 and abs(m.y - 740) <= 10


def test_use_more_dialog_outranks_the_quick_use_popup_and_the_mount_screen():
    assert detect({"use_more_title", "quick_use_title", "mount_choice_button"}).state is State.USE_MORE


def test_real_use_more_frame_is_use_more_with_its_confirm_button():
    import os
    import cv2
    path = "tests/frames/th_usemore_dialog1.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread(path), "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "USE_MORE"
    m = snap.matches["faction_confirm_button"]
    assert abs(m.x - 946) <= 6 and abs(m.y - 619) <= 6


def test_real_mount_frame_exposes_the_rooster_label():
    import os
    import cv2
    path = "tests/frames/th_usemore_mount1.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread(path), "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "MOUNT_CHOICE" and "mount_animal_rooster" in snap.matches


def test_reputation_title_outranks_the_generic_menu_screen():
    assert detect({"reputation_title", "menu_back_arrow"}).state is State.REPUTATION_PAGE


def test_real_reputation_frame_exposes_its_three_buttons():
    import os
    import cv2
    path = "tests/frames/th_reputation1.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread(path), "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "REPUTATION_PAGE"
    ready, claim, promote = (snap.matches[k] for k in
                             ("rep_ready_button", "rep_claim_button", "rep_promote_button"))
    assert abs(ready.x - 1484) <= 6 and abs(ready.y - 362) <= 6
    assert abs(claim.x - 801) <= 6 and abs(claim.y - 804) <= 6
    assert abs(promote.x - 1311) <= 6 and abs(promote.y - 811) <= 6


def test_rank_up_done_hint_is_tap_to_continue():
    assert detect({"tap_close_blank_text"}).state is State.TAP_TO_CONTINUE


def test_real_rank_up_done_frame_is_tap_to_continue_with_its_hint():
    import os
    import cv2
    path = "tests/frames/th_rankup_done1.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread(path), "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "TAP_TO_CONTINUE"
    m = snap.matches["tap_close_blank_text"]
    assert abs(m.x - 800) <= 8 and abs(m.y - 847) <= 8


def test_real_quest_panel_frame_exposes_the_green_check():
    import os
    import cv2
    path = "tests/frames/th_quest_checks1.png"
    if not os.path.exists(path):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    snap = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld").detect(
        cv2.imread(path), "com.efun.aerxjhw.sea.ld")
    assert snap.state.name == "FARMING" and snap.matches["quest_done_check"].y == 325


def test_real_qi_and_strong_frames():
    import os
    import cv2
    if not os.path.exists("tests/frames/th_qi_page2.png"):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    d = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld")
    pkg = "com.efun.aerxjhw.sea.ld"
    q = d.detect(cv2.imread("tests/frames/th_qi_page2.png"), pkg)
    assert q.state.name == "QI_PAGE" and "qi_upgrade_dot" in q.matches and "qi_slot_0" in q.matches
    assert d.detect(cv2.imread("tests/frames/th_strong_popup1.png"), pkg).state.name == "STRONG_POPUP"
    f = d.detect(cv2.imread("tests/frames/th_strong_btn1.png"), pkg)
    assert f.state.name == "FARMING" and "strong_dot" in f.matches


def test_real_bounty_frames():
    import os
    import cv2
    if not os.path.exists("tests/frames/th_bounty_board1.png"):
        pytest.skip("real frame missing")
    from bot.states.detector import Detector
    from bot.vision.templates import TemplateLibrary
    d = Detector(TemplateLibrary("assets/templates"), "com.efun.aerxjhw.sea.ld")
    pkg = "com.efun.aerxjhw.sea.ld"
    b = d.detect(cv2.imread("tests/frames/th_bounty_board1.png"), pkg)
    assert b.state.name == "BOUNTY_PAGE" and "bounty_accept_button" in b.matches
    a = d.detect(cv2.imread("tests/frames/th_bounty_accepted1.png"), pkg)
    assert a.state.name == "BOUNTY_PAGE" and a.matches["bounty_go_button"].x > 1200
    g = d.detect(cv2.imread("tests/frames/th_bounty_leave_dialog1.png"), pkg)
    assert g.state.name == "BOUNTY_DIALOG" and "bounty_cancel_button" in g.matches


def test_real_loading_splash_with_rotating_art_is_loading():
    """The splash art rotates (dragon, temple...): its bar cap is the cue, not the picture."""
    p = ROOT / "tests" / "frames" / "th_loading_splash1.png"
    if not p.exists():
        pytest.skip("frame missing")
    frame = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    snap = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(frame, PKG)
    assert snap.state is State.LOADING


def test_real_quest_panel_reports_the_exp_dungeon_category_row():
    p = ROOT / "tests" / "frames" / "th_quest_checks1.png"
    if not p.exists():
        pytest.skip("frame missing")
    frame = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    snap = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG).detect(frame, PKG)
    assert snap.state is State.FARMING
    assert 380 <= snap.matches["qcat_exp_dungeon"].y <= 392
