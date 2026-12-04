"""EXP-dungeon (level gate) handling, quest mode: policy + config (design D24)."""
import textwrap

import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.states.policy import Policy
from bot.states.types import (Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Tap,
                              Wait)
from bot.ui_points import DEFAULT_POINTS
from bot.vision.templates import Match


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(mode="quest", **kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def snap(state):
    return Snapshot(state)


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def waits(actions):
    return [a.seconds for a in actions if isinstance(a, Wait)]


def halted(actions):
    return any(isinstance(a, Halt) for a in actions)


def go_snap(x=1262, y=355):
    return Snapshot(State.EVENT_POPUP, matches={"event_go_button": Match(x, y, 0.99),
                                                "event_popup_close": Match(1455, 140, 0.99)})


def captured(actions, reason):
    return any(isinstance(a, Capture) and a.reason == reason for a in actions)


# ---- event popup / Go guard ------------------------------------------------------------------

def test_event_popup_in_quest_mode_taps_go_on_the_first_row_not_the_x():
    p, cfg, _ = make()
    actions = p.decide(go_snap())
    assert taps(actions) == [(1262, 355)] and any(isinstance(a, Wait) for a in actions)
    # without the Go template it is not the level-up popup (e.g. a promo ad): close, never guess
    assert taps(make()[0].decide(snap(State.EVENT_POPUP))) == [cfg.point("event_popup_close")]
    assert cfg.point("event_go") == (1262, 355)


def test_event_popup_in_other_modes_still_closes_with_the_x():
    p, _, _ = make(mode="level")
    assert taps(p.decide(go_snap())) == [(1455, 140)]


def test_go_guard_halts_after_max_taps_within_the_window():
    p, _, clock = make(event_go_max=3, event_go_window_s=900)
    for i in range(3):
        clock.t = i * 60
        actions = p.decide(go_snap())
        assert taps(actions) and not halted(actions)
    clock.t = 200
    actions = p.decide(go_snap())
    assert halted(actions) and not taps(actions)
    assert captured(actions, "level_gate_stuck")


def test_go_guard_forgets_taps_older_than_the_window():
    p, _, clock = make(event_go_max=3, event_go_window_s=900)
    for i in range(3):
        clock.t = i * 10
        p.decide(go_snap())
    clock.t = 1000
    actions = p.decide(go_snap())
    assert taps(actions) and not halted(actions)


def test_dungeon_result_resets_the_go_guard():
    p, cfg, clock = make(event_go_max=3)
    for i in range(3):
        clock.t = i
        p.decide(go_snap())
    clock.t = 10
    # D32: the result dialog is closed at the position its own button template matched; there is
    # no remembered point any more
    result = Snapshot(State.DUNGEON_RESULT, matches={"reward_btn_close": Match(800, 640, 0.99)})
    actions = p.decide(result)
    assert taps(actions) == [(800, 640)]
    assert "dungeon_result_close" not in DEFAULT_POINTS
    assert waits(actions) == [2.0]
    clock.t = 20
    assert not halted(p.decide(go_snap()))


# ---- dungeon page ----------------------------------------------------------------------------

def test_dungeon_page_taps_challenge_and_waits():
    p, cfg, _ = make()
    actions = p.decide(snap(State.DUNGEON_PAGE))
    assert taps(actions) == [cfg.point("dungeon_challenge")] == [(1312, 820)]
    assert waits(actions) == [5.0]


def test_dungeon_page_in_other_modes_just_backs_out():
    p, cfg, _ = make(mode="level")
    assert taps(p.decide(snap(State.DUNGEON_PAGE))) == [cfg.point("dungeon_page_back")] == [(45, 45)]


def test_challenge_without_entry_marks_exhausted_backs_out_and_next_go_halts():
    p, cfg, clock = make(dungeon_challenge_max_taps=2)
    assert taps(p.decide(snap(State.DUNGEON_PAGE))) == [cfg.point("dungeon_challenge")]
    clock.t = 6
    assert taps(p.decide(snap(State.DUNGEON_PAGE))) == [cfg.point("dungeon_challenge")]
    clock.t = 12
    assert taps(p.decide(snap(State.DUNGEON_PAGE))) == [cfg.point("dungeon_page_back")]
    clock.t = 15
    actions = p.decide(go_snap())
    assert halted(actions) and not taps(actions)
    assert captured(actions, "level_gate_stuck")


def test_entering_the_dungeon_resets_the_challenge_count():
    p, cfg, clock = make(dungeon_challenge_max_taps=2)
    p.decide(snap(State.DUNGEON_PAGE))
    clock.t = 6
    p.decide(snap(State.IN_DUNGEON))
    clock.t = 400
    p.decide(snap(State.DUNGEON_RESULT))
    clock.t = 410
    for _ in range(2):
        assert taps(p.decide(snap(State.DUNGEON_PAGE))) == [cfg.point("dungeon_challenge")]


# ---- inside the dungeon ----------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["level", "quest"])
def test_in_dungeon_never_taps_anything_for_the_whole_window(mode):
    p, _, clock = make(mode=mode)
    for t in range(0, 471, 5):
        clock.t = t
        assert p.decide(snap(State.IN_DUNGEON)) == []


def test_dungeon_overrun_captures_and_halts_at_481_seconds():
    p, _, clock = make(dungeon_max_s=480)
    p.decide(snap(State.IN_DUNGEON))
    clock.t = 480
    assert p.decide(snap(State.IN_DUNGEON)) == []
    clock.t = 481
    actions = p.decide(snap(State.IN_DUNGEON))
    assert halted(actions) and not taps(actions)
    assert captured(actions, "dungeon_overrun")


def test_dungeon_window_starts_at_the_challenge_tap():
    p, _, clock = make(dungeon_max_s=480)
    p.decide(snap(State.DUNGEON_PAGE))
    clock.t = 481
    assert halted(p.decide(snap(State.IN_DUNGEON)))


def test_farming_inside_the_dungeon_window_gives_no_quest_tap():
    p, _, clock = make(quest_tap_interval_s=15)
    p.decide(snap(State.IN_DUNGEON))
    clock.t = 100
    assert p.decide(snap(State.FARMING)) == []


def test_quest_panel_timer_is_normal_again_after_the_result_is_closed():
    p, cfg, clock = make(quest_tap_interval_s=15)
    p.decide(snap(State.IN_DUNGEON))
    clock.t = 100
    p.decide(snap(State.DUNGEON_RESULT))
    clock.t = 105
    assert taps(p.decide(snap(State.FARMING))) == [cfg.point("quest_panel")]


def test_unknown_inside_the_dungeon_window_captures_but_never_presses_back():
    p, _, clock = make(on_unknown="recover", unknown_back_s=20, unknown_restart_s=90)
    p.decide(snap(State.IN_DUNGEON))
    seen = []
    for t in (1, 25, 60, 100, 300):
        clock.t = t
        seen += p.decide(snap(State.UNKNOWN))
    assert not any(isinstance(a, (Back, Tap, StopApp, StartApp, Halt)) for a in seen)
    assert any(isinstance(a, Capture) for a in seen)


def test_death_clears_the_dungeon_window():
    p, _, clock = make(quest_tap_interval_s=15)
    p.decide(snap(State.IN_DUNGEON))
    clock.t = 5
    p.decide(snap(State.DEAD))
    clock.t = 30
    assert taps(p.decide(snap(State.FARMING))) == [(200, 235)]


def test_auto_mode_and_map_open_are_unchanged_inside_the_window():
    p, cfg, clock = make(map_open_max_s=15)
    p.decide(snap(State.IN_DUNGEON))
    assert p.decide(snap(State.AUTO_MODE)) == []
    clock.t = 1
    assert p.decide(snap(State.MAP_OPEN)) == []
    clock.t = 20
    assert taps(p.decide(snap(State.MAP_OPEN))) == [cfg.point("map_close")]


def test_there_is_deliberately_no_tap_point_for_the_in_dungeon_exit_button():
    # the "ออก" button is top-right (~1480,60): tapping it leaves the dungeon
    for name, (x, y) in DEFAULT_POINTS.items():
        if name.startswith(("dungeon_", "event_go")):
            assert not (abs(x - 1480) < 80 and abs(y - 60) < 60), name
    # only the boss *result* dialog's own "ออก" (a different button) has an exit point (D27)
    assert [n for n in DEFAULT_POINTS if "exit" in n] == ["boss_result_exit"]


# ---- config ----------------------------------------------------------------------------------

MINIMAL = """
    ldplayer_path: 'D:\\LDPlayer\\LDPlayer9'
    mode: quest
"""


def write(tmp_path, text):
    p = tmp_path / "bot.yaml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_dungeon_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert (cfg.dungeon_max_s, cfg.event_go_max) == (480.0, 10)
    assert (cfg.event_go_window_s, cfg.dungeon_challenge_max_taps) == (900.0, 2)


@pytest.mark.parametrize("key,bad", [
    ("dungeon_max_s", "abc"), ("dungeon_max_s", "300"), ("dungeon_max_s", "100"),
    ("event_go_max", "'3'"), ("event_go_max", "2.5"), ("event_go_max", "0"),
    ("event_go_window_s", "x"), ("event_go_window_s", "0"),
    ("dungeon_challenge_max_taps", "1.5"), ("dungeon_challenge_max_taps", "0"),
])
def test_dungeon_keys_validated(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write(tmp_path, MINIMAL + f"    {key}: {bad}\n"))


def test_dungeon_keys_accept_valid_values(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL + "    dungeon_max_s: 301\n    event_go_max: 5\n"
                                                "    event_go_window_s: 60\n"
                                                "    dungeon_challenge_max_taps: 1\n"))
    assert (cfg.dungeon_max_s, cfg.event_go_max, cfg.dungeon_challenge_max_taps) == (301.0, 5, 1)


# ---- promo banners share the popup's X but are not the level-up popup ------------------------

def test_event_popup_without_the_go_button_is_closed_not_tapped_at_a_guessed_spot():
    from bot.vision.templates import Match
    p, cfg, _ = make()
    promo = Snapshot(State.EVENT_POPUP, matches={"event_popup_close": Match(1440, 130, 0.95)})
    actions = p.decide(promo)
    assert taps(actions) == [(1440, 130)]  # the X where it really is; never the remembered Go point
    assert cfg.point("event_go") not in taps(actions)


def test_promo_banner_never_counts_towards_the_go_guard():
    from bot.vision.templates import Match
    p, _, _ = make(event_go_max=2)
    promo = Snapshot(State.EVENT_POPUP, matches={"event_popup_close": Match(1440, 130, 0.95)})
    for _ in range(6):
        assert not any(isinstance(a, Halt) for a in p.decide(promo))


def test_real_level_up_popup_still_taps_go_where_the_template_matched():
    from bot.vision.templates import Match
    p, _, _ = make()
    real = Snapshot(State.EVENT_POPUP, matches={"event_go_button": Match(1262, 355, 0.99),
                                               "event_popup_close": Match(1457, 140, 0.95)})
    assert taps(p.decide(real)) == [(1262, 355)]
