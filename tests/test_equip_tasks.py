"""D56: the gem-socketing and enhancing components, driven by real frames (tests/frames)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.config import BotConfig
from bot.states.detector import Detector
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Snapshot, State, Swipe, Tap
from bot.tasks.enhance import Enhance
from bot.tasks.socket_gem import SocketGem
from bot.vision import equip_list
from bot.vision.equip_list import EquipView, RowInfo
from bot.vision.templates import Match, TemplateLibrary

ROOT = Path(__file__).resolve().parents[1]
PKG = "com.efun.aerxjhw.sea.ld"
_DET = {}


def snap_of(name):
    p = ROOT / "tests" / "frames" / f"{name}.png"
    if not p.exists():
        pytest.skip(f"frame {name} missing")
    if "d" not in _DET:
        _DET["d"] = Detector(TemplateLibrary(ROOT / "assets" / "templates"), PKG)
    frame = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    return _DET["d"].detect(frame, PKG)


def cfg(**kw):
    return BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw)


SIG = b"" * 768  # an unchanged list picture: a scroll-to-top swipe "moves nothing" = already at the top


def view(selected, rows):
    return EquipView(selected, rows, SIG)


def prime(comp, snap):
    """First visit step: the component scrolls to the top; the same list picture again = at the top."""
    out = comp.on_page(snap)
    assert any(isinstance(a, Swipe) for a in out), out
    return comp


def taps(actions):
    return [(a.x, a.y, a.label) for a in actions if isinstance(a, Tap)]


# ---- detector + list geometry ------------------------------------------------------------------
@pytest.mark.parametrize("frame,state", [
    ("th_gem_page_empty1", State.GEM_PAGE), ("th_gem_after1", State.GEM_PAGE),
    ("th_gem_picker1", State.GEM_PICKER),
    ("th_enhance_page1", State.ENHANCE_PAGE), ("th_enhance_maxed1", State.ENHANCE_PAGE)])
def test_real_frames_are_read_as_their_page(frame, state):
    assert snap_of(frame).state is state


def test_gem_rows_count_filled_circles_and_levels_read_digits():
    v = snap_of("th_gem_slot2_done1").equip
    assert [r.gems for r in v.rows][:4] == [1, 2, 0, 0] and v.selected == 266
    v = snap_of("th_enhance_maxed1").equip
    assert [r.level for r in v.rows][:3] == [0, 5, 0]
    assert snap_of("th_enhance_after1").equip.rows[1].level == 1


def test_selected_row_centre_follows_the_list_scroll():
    assert snap_of("th_gem_after1").equip.selected == 330
    assert snap_of("th_gem_slot2_done1").equip.selected == 266


# ---- socket_gem --------------------------------------------------------------------------------
def gem(snap, **kw):
    g = prime(SocketGem(cfg(**kw)), snap)
    return g, g.on_page(snap)


def test_gem_first_step_scrolls_to_the_top():
    out = SocketGem(cfg()).on_page(snap_of("th_gem_page_empty1"))
    assert [type(a) for a in out][0] is Swipe and out[0].y2 > out[0].y1  # drag down = towards the top


def test_gem_empty_item_selected_opens_the_picker_via_the_plus_box():
    _, out = gem(snap_of("th_gem_page_empty1"))
    assert [t[2] for t in taps(out)] == ["gem_plus"]


def test_gem_with_a_gem_chosen_presses_fuse():
    _, out = gem(snap_of("th_gem_selected1"))
    assert [t[2] for t in taps(out)] == ["gem_fuse"]


def test_gem_picker_taps_the_first_tile_then_gives_up_after_the_cap():
    g = SocketGem(cfg(gem_pick_max=2))
    s = snap_of("th_gem_picker1")
    assert taps(g.on_picker(s)) == [(845, 360, "gem_pick")]
    g.on_picker(s)
    out = g.on_picker(s)
    assert any(isinstance(a, Capture) for a in out) and any(isinstance(a, Back) for a in out)


def test_gem_tier_one_goes_to_the_first_item_without_a_gem():
    _, out = gem(snap_of("th_gem_slot2_done1"))  # sword 1, robe 2, helmet 0
    assert taps(out) == [(450, 381, "gem_row")]


def test_gem_scrolls_down_when_every_visible_item_is_full_and_leaves_at_the_end():
    rows = tuple(RowInfo(215 + 115 * i, gems=2) for i in range(4))
    s = Snapshot(State.GEM_PAGE, equip=view(215, rows))
    g, out = gem(s, gem_max_slot=1)
    assert isinstance(out[0], Swipe) and out[0].y2 < out[0].y1  # drag up = rows below
    out = g.on_page(s)  # the picture did not change: the end of the list, last tier
    assert any(isinstance(a, Back) for a in out) and not taps(out)


def test_gem_goes_back_to_the_top_for_the_next_tier_at_the_list_end():
    rows = tuple(RowInfo(215 + 115 * i, gems=1) for i in range(4))
    s = Snapshot(State.GEM_PAGE, equip=view(215, rows))
    g, out = gem(s)               # tier 1 is full: scroll down
    assert out[0].y2 < out[0].y1
    out = g.on_page(s)            # nothing moved: tier 2 starts, back to the top
    assert isinstance(out[0], Swipe) and out[0].y2 > out[0].y1
    out = g.on_page(s)            # at the top (unchanged): tier 2 wants slot 2 on the first row
    assert not any(isinstance(a, Swipe) for a in out)


def test_gem_slot_three_is_never_filled_by_default():
    rows = tuple(RowInfo(215 + 115 * i, gems=2) for i in range(3))
    s = Snapshot(State.GEM_PAGE, equip=view(215, rows))
    g, _ = gem(s)
    g.on_page(s)
    outs = [g.on_page(s) for _ in range(3)]
    assert not any(t for o in outs for t in taps(o))


def test_gem_task_off_backs_out():
    out = SocketGem(cfg(tasks={"socket_gem": False})).on_page(snap_of("th_gem_page_empty1"))
    assert any(isinstance(a, Back) for a in out) and not taps(out)


def test_gem_stuck_page_is_captured_and_left():
    s = snap_of("th_gem_selected1")  # fuse pressed again and again, nothing changes
    g, _ = gem(s, gem_pick_max=1)
    outs = [g.on_page(s) for _ in range(8)]
    assert any(isinstance(a, Capture) for o in outs for a in o)
    assert any(isinstance(a, Back) for a in outs[-1])


# ---- enhance -----------------------------------------------------------------------------------
def enh(snap, **kw):
    e = prime(Enhance(cfg(**kw)), snap)
    return e


def test_enhance_scrolls_to_the_top_then_starts_at_the_top_visible_row_then_presses():
    s = snap_of("th_enhance_page1")  # all +0, robe selected, sword row cut off at the top
    e = enh(s)
    assert taps(e.on_page(s)) == [(450, 180, "enh_row")]
    assert [t[2] for t in taps(e.on_page(s))] == ["enh_press"]


def test_enhance_capped_item_moves_to_the_row_below():
    s = snap_of("th_enhance_maxed1")  # robe at +5 with the "เลเวลตันแล้ว" label; others +0
    e = enh(s)
    e.on_page(s)  # the pass starts
    assert taps(e.on_page(s)) == [(450, 381, "enh_row")]


def test_enhance_target_is_the_next_tier_above_the_lowest_item():
    rows = (RowInfo(266, level=5), RowInfo(381, level=5), RowInfo(496, level=5))
    s = Snapshot(State.ENHANCE_PAGE, equip=view(266, rows), matches={"enh_button": Match(1070, 845, 1.0)})
    e = enh(s)
    e.on_page(s)
    assert [t[2] for t in taps(e.on_page(s))] == ["enh_press"]  # +5 < +10: press
    rows = (RowInfo(266, level=5), RowInfo(381, level=0))
    s2 = Snapshot(State.ENHANCE_PAGE, equip=view(266, rows), matches={"enh_button": Match(1070, 845, 1.0)})
    e2 = enh(s2)
    e2.on_page(s2)
    assert taps(e2.on_page(s2)) == [(450, 381, "enh_row")]  # lowest is +0: tier +5, this row is done


def test_enhance_unreadable_level_is_never_pressed():
    rows = (RowInfo(266, level=2), RowInfo(381, level=None))
    s = Snapshot(State.ENHANCE_PAGE, equip=view(381, rows), matches={"enh_button": Match(1070, 845, 1.0)})
    e = enh(s)
    e.on_page(s)
    assert not any(t[2] == "enh_press" for t in taps(e.on_page(s)))


def test_enhance_press_cap_per_item_then_next_row():
    rows = (RowInfo(266, level=0), RowInfo(381, level=0))
    s = Snapshot(State.ENHANCE_PAGE, equip=view(266, rows), matches={"enh_button": Match(1070, 845, 1.0)})
    e = enh(s, enhance_press_max=2)
    got = [taps(e.on_page(s)) for _ in range(4)]
    assert [t[0][2] for t in got[:3]] == ["enh_press", "enh_press", "enh_row"]
    assert got[2] == [(450, 381, "enh_row")]


def test_enhance_bottom_of_the_visible_list_scrolls_and_the_list_end_backs_out():
    rows = (RowInfo(841, level=5),)  # the only (and selected) visible row sits at the list bottom
    s = Snapshot(State.ENHANCE_PAGE, equip=view(841, rows), matches={"enh_maxed": Match(1070, 800, 1.0)})
    e = enh(s)
    out = e.on_page(s)  # the selected row is the last visible one: scroll down
    assert isinstance(out[0], Swipe) and out[0].y2 < out[0].y1
    out = e.on_page(s)  # the picture did not change: the end of the list
    assert any(isinstance(a, Back) for a in out)


def test_enhance_short_list_ends_at_its_last_row_instead_of_tapping_empty_space():
    """fresh4/6 2026-12-11: five rows (all +5, tier reached), last row selected at y=673; the row 'below' is
    empty space inside the list area: the bot tapped (450, 788) 2,500 times in 3.5 h."""
    rows = tuple(RowInfo(y, level=5) for y in (212, 327, 442, 557, 673))
    s = Snapshot(State.ENHANCE_PAGE, equip=view(673, rows), matches={"enh_maxed": Match(1070, 800, 1.0)})
    e = enh(s)
    for _ in range(3):
        out = e.on_page(s)
        assert not any(isinstance(a, Tap) and a.label == "enh_row" and a.y > 700 for a in out), out
    assert any(isinstance(a, Back) for a in out)


def test_enhance_task_off_backs_out():
    off = Enhance(cfg(tasks={"enhance": False})).on_page(snap_of("th_enhance_page1"))
    assert any(isinstance(a, Back) for a in off) and not taps(off)


def test_unreadable_list_waits_instead_of_ending_the_pass():
    blank = Snapshot(State.GEM_PAGE, equip=view(None, ()))
    g = SocketGem(cfg())
    assert not any(isinstance(a, Back) for a in g.on_page(blank))
    outs = [g.on_page(blank) for _ in range(8)]
    assert any(isinstance(a, Capture) for o in outs for a in o) and any(isinstance(a, Back) for a in outs[-1])
    e = Enhance(cfg())
    assert not any(isinstance(a, Back) for a in e.on_page(Snapshot(State.ENHANCE_PAGE, equip=view(None, ()))))


def test_list_rows_are_found_without_the_golden_frame_after_a_scroll():
    v = snap_of("th_enhance_list_scrolled1").equip  # the selected sword scrolled off screen
    assert v.selected is None and [r.cy for r in v.rows][:3] == [152, 267, 382]
    top = snap_of("th_enhance_list_top1").equip
    assert top.selected == 215 and not equip_list.same_list(top.sig, v.sig)
    assert equip_list.same_list(top.sig, top.sig)


# ---- policy wiring -----------------------------------------------------------------------------
def test_policy_routes_the_pages_in_quest_mode_and_backs_out_otherwise():
    p = Policy(cfg(), lambda: 100.0)
    out = p.decide(snap_of("th_gem_page_empty1"))
    assert isinstance(out[0], Swipe)  # scroll-to-top first
    assert [t[2] for t in taps(p.decide(snap_of("th_gem_page_empty1")))] == ["gem_plus"]
    assert isinstance(p.decide(snap_of("th_enhance_page1"))[0], Swipe)
    lvl = Policy(BotConfig(ldplayer_path=r"D:\LD", mode="level"), lambda: 100.0)
    for f in ("th_gem_page_empty1", "th_gem_picker1", "th_enhance_page1"):
        assert any(isinstance(a, Back) for a in lvl.decide(snap_of(f)))


def test_unreadable_list_waits_instead_of_ending_the_pass():
    blank = Snapshot(State.GEM_PAGE, equip=view(None, ()))
    g = SocketGem(cfg())
    assert not any(isinstance(a, Back) for a in g.on_page(blank))
    outs = [g.on_page(blank) for _ in range(6)]
    assert any(isinstance(a, Capture) for o in outs for a in o) and any(isinstance(a, Back) for a in outs[-1])
    e = Enhance(cfg())
    assert not any(isinstance(a, Back) for a in e.on_page(Snapshot(State.ENHANCE_PAGE, equip=view(None, ()))))


# ---- D57: the promotion requirement "ฝังอัญมณี 1 ครั้ง" on the reputation page ---------------------
def test_reputation_blocked_promotion_follows_the_gem_goto_not_promote():
    s = snap_of("th_reputation_promote_blocked1")
    assert s.state is State.REPUTATION_PAGE
    assert "rep_goto_button" in s.matches and "rep_goto_gem_row" in s.matches
    out = Policy(cfg(), lambda: 100.0).decide(s)
    assert [t[2] for t in taps(out)] == ["rep_goto_gem"]
    assert abs(taps(out)[0][1] - 422) < 12


def test_reputation_never_presses_promote_while_a_condition_is_open():
    p = Policy(cfg(tasks={"socket_gem": False}), lambda: 100.0)
    out = p.decide(snap_of("th_reputation_promote_blocked1"))
    assert not any(t[2] == "rep_promote_button" for t in taps(out))
    assert any(isinstance(a, Back) for a in out)


def test_reputation_goto_loop_ends_in_a_halt():
    from bot.states.types import Halt
    p = Policy(cfg(reputation_total_max=2, reputation_taps_per_visit=9), lambda: 100.0)
    s = snap_of("th_reputation_promote_blocked1")
    outs = [p.decide(s) for _ in range(3)]
    assert any(isinstance(a, Halt) for a in outs[-1])


def test_reputation_level_farm_row_presses_goto_once_then_waits_out_the_cooldown():
    clock = [100.0]
    p = Policy(cfg(rep_farm_cooldown_s=180), lambda: clock[0])
    s = snap_of("th_reputation_farm_row1")
    assert s.state is State.REPUTATION_PAGE and "rep_goto_farm_row" in s.matches
    out = p.decide(s)
    assert [t[2] for t in taps(out)] == ["rep_goto_farm"]
    p.decide(Snapshot(State.FARMING))  # left the page; the game hunts
    clock[0] = 130.0
    out = p.decide(s)  # back again too soon: no second "ไป" and never promote (the Lv row may be claimed)
    assert not {"rep_goto_farm", "rep_promote_button"} & {t[2] for t in taps(out)}
    clock[0] = 400.0
    p.decide(Snapshot(State.FARMING))
    assert [t[2] for t in taps(p.decide(s))] == ["rep_goto_farm"]


def test_executor_runs_a_swipe_through_the_driver():
    from bot.states.executor import Executor

    class Drv:
        def __init__(self):
            self.calls = []

        def swipe(self, *a):
            self.calls.append(a)

    d = Drv()
    ex = Executor(d, sleep=lambda s: None)
    assert ex.execute([Swipe(390, 760, 390, 300, 500)], np.zeros((10, 10, 3), np.uint8)) is None
    assert d.calls == [(390, 760, 390, 300, 500)]


def test_enhance_effect_popup_presses_its_own_confirm_and_keeps_the_pass():
    s = snap_of("th_enhance_effect1")
    assert s.state is State.ENHANCE_EFFECT
    p = Policy(cfg(), lambda: 100.0)
    out = p.decide(s)
    assert [t[2] for t in taps(out)] == ["enh_effect_confirm"] and abs(taps(out)[0][0] - 800) < 20
    p.decide(snap_of("th_enhance_page1"))  # the pass state survives the popup (not left)
    for _ in range(5):
        out = p.decide(s)
    assert any(isinstance(a, Back) for a in out)  # capped


def test_no_quest_taps_while_the_game_hunts_for_the_level_condition():
    clock = [100.0]
    p = Policy(cfg(rep_farm_cooldown_s=300, quest_tap_interval_s=15), lambda: clock[0])
    p.decide(snap_of("th_reputation_farm_row1"))  # pressed "ไป": hunting for 300 s
    clock[0] = 140.0
    assert p.decide(Snapshot(State.FARMING)) == []
    clock[0] = 450.0
    assert any(t[2] == "quest_panel" for t in taps(p.decide(Snapshot(State.FARMING))))


def test_level_condition_with_scrolled_text_is_still_the_farm_row():
    s = snap_of("th_reputation_farm_row2")  # "เลเวลหรือ Lv.25 ขึ้นไป 100 ตัว 38/100"
    assert s.state is State.REPUTATION_PAGE and "rep_goto_farm_row2" in s.matches
    out = Policy(cfg(), lambda: 100.0).decide(s)
    assert [t[2] for t in taps(out)] == ["rep_goto_farm"]


# ---- level gate popup after the EXP dungeon is used up -----------------------------------------------
def test_level_gate_rotates_through_the_other_activity_rows_before_halting():
    from bot.states.types import Halt
    clock = [100.0]
    p = Policy(cfg(event_rows_max=4), lambda: clock[0])
    p._dungeon_exhausted = True
    s = snap_of("th_levelgate_rows1")
    assert s.state is State.EVENT_POPUP and "event_go_button" in s.matches
    ys = []
    for i in range(4):
        clock[0] += 5
        out = p.decide(s)
        ys.append(taps(out)[0][1])
    base = s.matches["event_go_button"].y
    assert ys == [base, base + 150, base + 300, base]
    clock[0] += 5
    assert any(isinstance(a, Halt) for a in p.decide(s))
