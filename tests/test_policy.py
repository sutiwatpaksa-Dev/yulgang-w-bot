import pytest

from bot.config import BotConfig
from bot.states.policy import Policy
from bot.states.types import (Back, Capture, Halt, Snapshot, StartApp, State, StopApp, Tap,
                              Wait)


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(**kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="level", **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def snap(state):
    return Snapshot(state)


def taps(actions):
    return [(a.x, a.y) for a in actions if isinstance(a, Tap)]


def kinds(actions):
    return [type(a).__name__ for a in actions]


def fail_restart(p):
    """Drive one game restart through the restart path shared by every failure (the 3rd
    consecutive load-error dialog restarts the game); returns that poll's actions.
    (These tests used a bare DISCONNECTED snapshot before D30 made that a confirm-tap screen.)"""
    for _ in range(2):
        p.decide(snap(State.LOAD_FAILED))
    return p.decide(snap(State.LOAD_FAILED))


# ---- simple one-action states ------------------------------------------------------

@pytest.mark.parametrize("state,point", [
    (State.ANNOUNCEMENT, "announcement_close"),
    (State.LOGIN_ENTER, "enter_game"),
    (State.CHAR_SELECT, "char_enter"),
    (State.POPUP_QUICKUSE, "quickuse_close"),
    (State.CUTSCENE, "cutscene_skip"),
])
def test_blocking_screens_are_dismissed_with_their_button(state, point):
    p, cfg, _ = make()
    actions = p.decide(snap(state))
    assert taps(actions) == [cfg.point(point)]
    assert any(isinstance(a, Wait) for a in actions)  # give the UI time to react


def test_config_point_override_is_used():
    p, cfg, _ = make(points={"announcement_close": (1, 2)})
    assert taps(p.decide(snap(State.ANNOUNCEMENT))) == [(1, 2)]


def test_not_running_starts_the_game_and_waits():
    p, _, _ = make()
    actions = p.decide(snap(State.NOT_RUNNING))
    assert isinstance(actions[0], StartApp)
    assert isinstance(actions[1], Wait) and actions[1].seconds >= 10


def test_farming_needs_no_action():
    p, _, _ = make()
    assert p.decide(snap(State.FARMING)) == []


# ---- death handling -------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["revive_spawn", "revive_in_place", "revive_in_place_free"])
def test_dead_taps_the_configured_revive_option(mode):
    p, cfg, _ = make(revive_mode=mode)
    assert taps(p.decide(snap(State.DEAD))) == [cfg.point(mode)]


def test_default_revive_is_free_spawn_option():
    p, cfg, _ = make()
    assert taps(p.decide(snap(State.DEAD))) == [cfg.point("revive_spawn")]


def test_one_death_is_counted_once_even_if_dialog_stays_for_several_polls():
    p, _, clock = make(max_deaths_in_window=1)
    for _ in range(5):  # dialog still visible on several polls
        actions = p.decide(snap(State.DEAD))
        assert not any(isinstance(a, Halt) for a in actions)
        clock.t += 1
    assert p.deaths_in_window == 1


def test_death_loop_halts_after_more_than_max_deaths_in_window():
    p, cfg, clock = make(max_deaths_in_window=3, death_window_s=600)
    for i in range(3):  # three deaths, each separated by farming
        assert not any(isinstance(a, Halt) for a in p.decide(snap(State.DEAD)))
        p.decide(snap(State.FARMING))
        clock.t += 100
    actions = p.decide(snap(State.DEAD))  # fourth death inside the window
    assert any(isinstance(a, Halt) for a in actions)
    assert any(isinstance(a, Capture) for a in actions)
    assert not taps(actions)  # does not keep reviving into the loop


def test_old_deaths_fall_out_of_the_window():
    p, _, clock = make(max_deaths_in_window=2, death_window_s=300)
    for _ in range(2):
        p.decide(snap(State.DEAD))
        p.decide(snap(State.FARMING))
        clock.t += 400  # each death older than the window by the next one
    assert not any(isinstance(a, Halt) for a in p.decide(snap(State.DEAD)))
    assert p.deaths_in_window == 1


# ---- map window ------------------------------------------------------------------------

def test_map_left_open_too_long_is_closed():
    p, cfg, clock = make(map_open_max_s=15)
    assert p.decide(snap(State.MAP_OPEN)) == []
    clock.t = 10
    assert p.decide(snap(State.MAP_OPEN)) == []
    clock.t = 16
    assert taps(p.decide(snap(State.MAP_OPEN))) == [cfg.point("map_close")]


def test_map_timer_resets_when_map_closes():
    p, _, clock = make(map_open_max_s=15)
    p.decide(snap(State.MAP_OPEN))
    clock.t = 10
    p.decide(snap(State.FARMING))
    clock.t = 20
    assert p.decide(snap(State.MAP_OPEN)) == []  # a fresh opening, not 20 s old


# ---- unknown screens escalate ------------------------------------------------------------

def test_unknown_captures_then_backs_out_then_restarts():
    p, _, clock = make(unknown_back_s=20, unknown_restart_s=90, on_unknown="recover")
    first = p.decide(snap(State.UNKNOWN))
    assert kinds(first) == ["Capture"]  # keep a picture of the unfamiliar screen
    clock.t = 10
    assert p.decide(snap(State.UNKNOWN)) == []
    clock.t = 21
    assert isinstance(p.decide(snap(State.UNKNOWN))[0], Back)
    clock.t = 30
    assert p.decide(snap(State.UNKNOWN)) == []  # Back only once per episode
    clock.t = 91
    restart = p.decide(snap(State.UNKNOWN))
    assert kinds(restart)[:4] == ["Capture", "StopApp", "Wait", "StartApp"]


def test_unknown_episode_resets_after_a_known_screen():
    p, _, clock = make(unknown_back_s=20, unknown_restart_s=90, on_unknown="recover")
    p.decide(snap(State.UNKNOWN))
    clock.t = 15
    p.decide(snap(State.FARMING))
    clock.t = 70
    # a new episode (Capture); had it continued the old one it would be past the Back threshold
    assert kinds(p.decide(snap(State.UNKNOWN))) == ["Capture"]


def test_after_restart_next_unknown_starts_a_new_episode():
    p, _, clock = make(unknown_back_s=20, unknown_restart_s=90, on_unknown="recover")
    p.decide(snap(State.UNKNOWN))
    clock.t = 95
    p.decide(snap(State.UNKNOWN))  # restart
    clock.t = 96
    assert kinds(p.decide(snap(State.UNKNOWN))) == ["Capture"]


# ---- states we cannot detect yet but must handle safely -----------------------------------------

def test_disconnected_without_a_confirm_button_captures_and_taps_nothing():
    # D30: the full disconnect policy (confirm taps, -406, restart after N confirms) lives in
    # tests/test_disconnect.py; a bare snapshot has no matched "ยืนยัน", so nothing may be tapped
    p, _, _ = make()
    assert kinds(p.decide(snap(State.DISCONNECTED))) == ["Capture"]


def test_challenge_never_taps_it_halts_and_keeps_a_picture():
    p, _, _ = make()
    actions = p.decide(snap(State.CHALLENGE))
    assert any(isinstance(a, Halt) for a in actions)
    assert any(isinstance(a, Capture) for a in actions)
    assert not taps(actions)


# ---- game's own "continuous mode" screen and loading screens ---------------------------------

def test_auto_mode_is_healthy_farming_and_is_never_tapped_or_backed_out_of():
    p, _, clock = make(unknown_back_s=20, unknown_restart_s=90, on_unknown="recover")
    for t in (0, 30, 60, 500):
        clock.t = t
        assert p.decide(snap(State.AUTO_MODE)) == []


def test_auto_mode_ends_an_unknown_episode():
    p, _, clock = make(unknown_back_s=20, unknown_restart_s=90)
    p.decide(snap(State.UNKNOWN))
    clock.t = 15
    p.decide(snap(State.AUTO_MODE))
    clock.t = 30  # would have been past the Back threshold if the episode had continued
    assert not any(isinstance(a, Back) for a in p.decide(snap(State.UNKNOWN)))


def test_loading_waits_quietly_then_restarts_if_it_never_ends():
    p, _, clock = make(unknown_back_s=20, unknown_restart_s=90)
    assert p.decide(snap(State.LOADING)) == []
    clock.t = 40  # never presses Back or captures during a normal load
    assert p.decide(snap(State.LOADING)) == []
    clock.t = 91
    actions = p.decide(snap(State.LOADING))
    assert kinds(actions)[:4] == ["Capture", "StopApp", "Wait", "StartApp"]


def test_loading_timer_resets_when_a_real_screen_appears():
    p, _, clock = make(unknown_restart_s=90)
    p.decide(snap(State.LOADING))
    clock.t = 60
    p.decide(snap(State.FARMING))
    clock.t = 100
    assert p.decide(snap(State.LOADING)) == []  # a new load, not 100 s old


def test_unknown_captures_are_rate_limited():
    p, _, clock = make(on_unknown="recover")
    assert kinds(p.decide(snap(State.UNKNOWN))) == ["Capture"]
    clock.t = 5
    p.decide(snap(State.FARMING))
    clock.t = 10
    assert p.decide(snap(State.UNKNOWN)) == []  # within the cooldown: no second picture
    clock.t = 20
    p.decide(snap(State.FARMING))
    clock.t = 100
    assert kinds(p.decide(snap(State.UNKNOWN))) == ["Capture"]  # cooldown over


# ---- quest mode ---------------------------------------------------------------------------

from bot.vision.templates import Match  # noqa: E402


def make_quest(**kw):
    cfg = BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw)
    clock = Clock()
    return Policy(cfg, clock), cfg, clock


def test_quest_mode_taps_the_quest_panel_while_farming_on_a_timer():
    p, cfg, clock = make_quest(quest_tap_interval_s=15)
    first = p.decide(snap(State.FARMING))
    assert taps(first) == [cfg.point("quest_panel")]
    clock.t = 10
    assert p.decide(snap(State.FARMING)) == []  # too soon
    clock.t = 16
    assert taps(p.decide(snap(State.FARMING))) == [cfg.point("quest_panel")]


def test_other_modes_never_tap_the_quest_panel():
    for mode in ("monster", "level"):
        cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, farm_monster="x")
        p = Policy(cfg, Clock())
        assert p.decide(snap(State.FARMING)) == []


def test_quest_detail_follow_button_in_quest_mode_uses_the_match_position():
    p, cfg, _ = make_quest()
    s = Snapshot(State.QUEST_DETAIL, matches={"quest_follow_button": Match(1300, 700, 0.99)})
    assert taps(p.decide(s)) == [(1300, 700)]
    assert taps(make_quest()[0].decide(snap(State.QUEST_DETAIL))) == [cfg.point("quest_follow")]


def test_quest_detail_is_closed_when_not_in_quest_mode():
    p, cfg, _ = make()  # mode=level
    assert taps(p.decide(snap(State.QUEST_DETAIL))) == [cfg.point("quest_detail_close")]


def test_boss_prompt_accepted_in_quest_mode_declined_otherwise():
    p, cfg, _ = make_quest()
    s = Snapshot(State.BOSS_PROMPT, matches={"boss_challenge_row": Match(1290, 620, 0.99)})
    assert taps(p.decide(s)) == [(1290, 620)]
    assert taps(make_quest()[0].decide(snap(State.BOSS_PROMPT))) == [cfg.point("boss_accept")]
    other, ocfg, _ = make()
    assert taps(other.decide(snap(State.BOSS_PROMPT))) == [ocfg.point("boss_cancel")]


def test_permanent_choice_halts_never_taps():
    p, _, _ = make_quest()
    actions = p.decide(snap(State.CHOICE_REQUIRED))
    assert any(isinstance(a, Halt) for a in actions)
    assert any(isinstance(a, Capture) for a in actions)
    assert not taps(actions)


@pytest.mark.parametrize("maker", [make, make_quest])
def test_mount_choice_taps_the_games_own_pick_for_me_button(maker):
    p, cfg, _ = maker()
    s = Snapshot(State.MOUNT_CHOICE, matches={"mount_choice_button": Match(800, 770, 0.99)})
    actions = p.decide(s)
    assert taps(actions) == [(800, 770)]
    assert any(isinstance(a, Wait) for a in actions)
    assert taps(maker()[0].decide(snap(State.MOUNT_CHOICE))) == [cfg.point("mount_choice")]



def test_event_popup_is_closed_with_its_x_in_every_mode_but_quest():
    # quest mode taps the popup's Go row instead (see the dungeon tests at the end)
    p, cfg, _ = make()
    s = Snapshot(State.EVENT_POPUP, matches={"event_popup_close": Match(1455, 140, 0.99)})
    assert taps(p.decide(s)) == [(1455, 140)]
    assert taps(make()[0].decide(snap(State.EVENT_POPUP))) == [cfg.point("event_popup_close")]


def test_quest_panel_not_tapped_while_a_popup_covers_the_screen():
    p, _, clock = make_quest(quest_tap_interval_s=15)
    p.decide(snap(State.EVENT_POPUP))
    clock.t = 100
    assert not any(isinstance(a, Tap) and (a.x, a.y) == (200, 235)
                   for a in p.decide(snap(State.EVENT_POPUP)))


@pytest.mark.parametrize("maker", [make, make_quest])
def test_tap_to_continue_taps_the_screen(maker):
    p, cfg, _ = maker()
    actions = p.decide(snap(State.TAP_TO_CONTINUE))
    assert taps(actions) == [cfg.point("tap_continue")]
    assert any(isinstance(a, Wait) for a in actions)


@pytest.mark.parametrize("maker", [make, make_quest])
def test_menu_screen_that_opened_by_itself_is_closed_with_back(maker):
    p, _, _ = maker()
    actions = p.decide(snap(State.MENU_SCREEN))
    assert isinstance(actions[0], Back)
    assert not taps(actions)  # never taps inside a menu (no buying/equipping by accident)


@pytest.mark.parametrize("maker", [make, make_quest])
def test_jigsaw_is_waited_out_untouched_and_a_stuck_one_halts_with_a_picture(maker):
    # 2026-12-02: left alone, the game solves the quest jigsaw by itself (fresh2 went on to the
    # next quest). So: keep one picture, touch nothing, never Back; halt only when it stays.
    p, cfg, clock = maker(jigsaw_wait_s=100)
    first = p.decide(snap(State.JIGSAW))
    assert any(isinstance(a, Capture) for a in first) and not any(isinstance(a, Halt) for a in first)
    clock.t = 60
    mid = p.decide(snap(State.JIGSAW))
    assert not any(isinstance(a, (Halt, Back)) for a in mid) and not taps(mid)
    assert not any(isinstance(a, Capture) for a in mid)  # one picture per episode
    clock.t = 101
    late = p.decide(snap(State.JIGSAW))
    assert any(isinstance(a, Halt) for a in late) and any(isinstance(a, Capture) for a in late)
    assert not taps(late) and not any(isinstance(a, Back) for a in late)


def test_a_jigsaw_that_solved_itself_starts_a_fresh_wait_next_time():
    p, _, clock = make_quest(jigsaw_wait_s=100)
    p.decide(snap(State.JIGSAW))
    clock.t = 50
    p.decide(snap(State.FARMING))
    clock.t = 300
    assert not any(isinstance(a, Halt) for a in p.decide(snap(State.JIGSAW)))
def guide_snap(known=True, x=1349, y=537, w=162, h=53):
    matches = {"guide_bubble": Match(x, y, 0.8, w, h)}
    if known:
        matches["guide_skills_text"] = Match(1349, 537, 0.95)
    return Snapshot(State.GUIDE_HINT, matches=matches)


def test_quest_mode_follows_a_known_guide_bubble_to_the_button_its_text_names():
    p, cfg, _ = make_quest()
    actions = p.decide(guide_snap())
    assert taps(actions) == [cfg.point("skills_button")]  # "แตะวิชายุทธ์" -> the Skills button
    assert any(isinstance(a, Wait) for a in actions)


def test_light_body_bubble_taps_the_more_icon_its_arrow_points_at():
    # new-account quest "เรียนรู้วิชาตัวเบาท่าที่ 1": the bubble's arrow points at "เพิ่มเติม"
    # (user-confirmed 2026-12-02); its menu then shows "แตะวิชายุทธ์", already mapped above
    p, cfg, _ = make_quest()
    s = Snapshot(State.GUIDE_HINT, matches={"guide_bubble": Match(1290, 337, 0.8, 309, 57),
                                            "guide_more_text": Match(1290, 337, 0.95)})
    assert taps(p.decide(s)) == [cfg.point("more_button")]
    assert 1500 < cfg.point("more_button")[0] < 1600 and cfg.point("more_button")[1] > 330


def test_support_bubble_taps_the_support_tab_and_repeat_guard_cuts_a_stuck_loop():
    p, cfg, clock = make_quest()
    s = Snapshot(State.GUIDE_HINT, matches={"guide_bubble": Match(659, 197, 0.8, 185, 62),
                                            "guide_support_text": Match(659, 197, 0.95)})
    assert taps(p.decide(s)) == [cfg.point("support_tab")]
    assert cfg.point("support_tab")[0] < 500 and cfg.point("support_tab")[1] < 260
    halted = False
    for i in range(1, cfg.guide_max_repeats + 3):  # the page keeps closing itself: no progress
        clock.t = i * 3
        halted = halted or any(isinstance(a, Halt) for a in p.decide(s))
    assert halted


def test_unknown_guide_bubble_is_never_guessed_at():
    p, cfg, _ = make_quest()
    actions = p.decide(guide_snap(known=False))
    assert not any(isinstance(a, Halt) for a in actions)  # grace period first
    assert any(isinstance(a, Capture) for a in actions)    # but keep a picture of it
    # the only tap allowed is the normal quest-panel one; never the bubble or the icon it names
    assert taps(actions) in ([], [cfg.point("quest_panel")])


def test_unknown_guide_bubble_that_stays_past_the_grace_period_halts_with_a_picture():
    p, _, clock = make_quest(guide_unknown_grace_s=30)
    p.decide(guide_snap(known=False))
    clock.t = 20
    assert not any(isinstance(a, Halt) for a in p.decide(guide_snap(known=False)))
    clock.t = 31
    actions = p.decide(guide_snap(known=False))
    assert any(isinstance(a, Halt) for a in actions) and any(isinstance(a, Capture) for a in actions)
    assert not taps(actions)


def test_unknown_guide_bubble_that_goes_away_is_forgotten():
    p, _, clock = make_quest(guide_unknown_grace_s=30)
    p.decide(guide_snap(known=False))
    clock.t = 10
    p.decide(snap(State.FARMING))
    clock.t = 100  # a new bubble much later is a new episode, not 100 s old
    assert not any(isinstance(a, Halt) for a in p.decide(guide_snap(known=False)))


def test_unknown_bubble_that_flickers_between_farming_and_hint_still_halts():
    # Real run (fresh2, 2026-12-02): the screen alternated FARMING / GUIDE_HINT for 7 minutes
    # on an unmapped bubble; the timer was reset on every FARMING frame so it never halted.
    p, _, clock = make_quest(guide_unknown_grace_s=30)
    halted = False
    for t in range(0, 120, 6):
        clock.t = t
        s = guide_snap(known=False) if (t // 6) % 2 == 0 else snap(State.FARMING)
        halted = halted or any(isinstance(a, Halt) for a in p.decide(s))
    assert halted


def test_unknown_guide_bubble_is_captured_once_per_episode_not_every_poll():
    p, _, clock = make_quest(guide_unknown_grace_s=30)
    first = p.decide(guide_snap(known=False))
    clock.t = 5
    second = p.decide(guide_snap(known=False))
    assert sum(isinstance(a, Capture) for a in first) == 1
    assert not any(isinstance(a, Capture) for a in second)


def test_other_modes_ignore_the_guide_bubble():
    p, _, _ = make()
    assert p.decide(guide_snap()) == []
    assert p.decide(guide_snap(known=False)) == []


def test_guide_bubble_that_never_goes_away_halts_instead_of_looping():
    p, _, _ = make_quest(guide_max_repeats=5)
    for _ in range(5):
        assert not any(isinstance(a, Halt) for a in p.decide(guide_snap()))
    actions = p.decide(guide_snap())
    assert any(isinstance(a, Halt) for a in actions) and any(isinstance(a, Capture) for a in actions)


def test_guide_repeat_counter_resets_when_something_else_shows():
    p, _, _ = make_quest(guide_max_repeats=3)
    for _ in range(3):
        p.decide(guide_snap())
    p.decide(snap(State.FARMING))
    assert not any(isinstance(a, Halt) for a in p.decide(guide_snap()))


@pytest.mark.parametrize("maker", [make, make_quest])
def test_quit_dialog_always_answers_keep_playing_never_exit(maker):
    p, cfg, _ = maker()
    for _ in range(3):
        actions = p.decide(snap(State.QUIT_CONFIRM))
        assert taps(actions) == [cfg.point("quit_cancel")]
    assert cfg.point("quit_cancel") != (945, 618)  # that is the "ออกจากเกม" button on the right


# ---- unknown screens: stop and let a human look (default) ----------------------------------

def test_default_policy_for_unknown_screens_is_to_halt():
    assert BotConfig(ldplayer_path=r"D:\LD", mode="level").on_unknown == "halt"


def test_unknown_screen_halts_with_a_picture_after_it_persists_and_never_presses_back():
    p, _, clock = make(unknown_halt_s=8)
    first = p.decide(snap(State.UNKNOWN))
    assert kinds(first) == ["Capture"] and not any(isinstance(a, Back) for a in first)
    clock.t = 5
    assert p.decide(snap(State.UNKNOWN)) == []  # transitions flicker: not yet
    clock.t = 9
    actions = p.decide(snap(State.UNKNOWN))
    assert any(isinstance(a, Halt) for a in actions) and any(isinstance(a, Capture) for a in actions)
    assert not any(isinstance(a, (Back, StopApp, StartApp)) for a in actions)


def test_short_unknown_flicker_does_not_halt():
    p, _, clock = make(unknown_halt_s=8)
    p.decide(snap(State.UNKNOWN))
    clock.t = 3
    p.decide(snap(State.FARMING))
    clock.t = 20
    assert not any(isinstance(a, Halt) for a in p.decide(snap(State.UNKNOWN)))


def test_recover_mode_never_halts_on_unknown_screens():
    p, _, clock = make(on_unknown="recover", unknown_halt_s=8)
    p.decide(snap(State.UNKNOWN))
    clock.t = 15
    assert not any(isinstance(a, Halt) for a in p.decide(snap(State.UNKNOWN)))


# ---- load-failed dialog + restart back-off -------------------------------------------------

def starts(actions):
    return sum(isinstance(a, StartApp) for a in actions)


def waits(actions):
    return [a.seconds for a in actions if isinstance(a, Wait)]


def test_load_failed_taps_retry_and_never_exit_or_close():
    from bot.ui_points import DEFAULT_POINTS
    p, cfg, _ = make()
    for _ in range(2):
        actions = p.decide(snap(State.LOAD_FAILED))
        assert taps(actions) == [cfg.point("load_retry")] == [(940, 618)]
        x, _y = taps(actions)[0]
        assert x > 800  # the "ออก" (exit) button is on the left: never tapped
        assert any(isinstance(a, Wait) for a in actions)
        assert not any(isinstance(a, (StopApp, StartApp, Back)) for a in actions)
    # no tap point anywhere near the exit button (~658, 618)
    assert not any(abs(x - 658) < 60 and abs(y - 618) < 40
                   for name, (x, y) in DEFAULT_POINTS.items() if name != "quit_cancel")


def test_load_failed_retry_wait_comes_from_config():
    p, _, _ = make(load_fail_retry_wait_s=7.0)
    assert waits(p.decide(snap(State.LOAD_FAILED))) == [7.0]


def test_load_failed_escalates_to_a_restart_on_the_third_dialog():
    p, cfg, _ = make()
    for _ in range(2):
        assert taps(p.decide(snap(State.LOAD_FAILED))) == [cfg.point("load_retry")]
    third = p.decide(snap(State.LOAD_FAILED))
    assert kinds(third)[:4] == ["Capture", "StopApp", "Wait", "StartApp"]
    assert third[0].reason == "load_fail" and taps(third) == []
    # counter was reset: the next dialog taps retry again
    assert taps(p.decide(snap(State.LOAD_FAILED))) == [cfg.point("load_retry")]


def test_load_fail_count_survives_the_cold_start_loop():
    p, cfg, _ = make()
    for s in (State.LOAD_FAILED, State.ANNOUNCEMENT, State.LOGIN_ENTER):
        p.decide(snap(s))
    second = p.decide(snap(State.LOAD_FAILED))
    assert taps(second) == [cfg.point("load_retry")]  # 2nd dialog: still a retry
    assert starts(p.decide(snap(State.LOAD_FAILED))) == 1  # 3rd: restart


@pytest.mark.parametrize("healthy", [State.FARMING, State.AUTO_MODE])
def test_healthy_state_resets_the_load_fail_count(healthy):
    p, cfg, _ = make()
    p.decide(snap(State.LOAD_FAILED))
    p.decide(snap(State.LOAD_FAILED))
    p.decide(snap(healthy))
    for _ in range(2):
        assert taps(p.decide(snap(State.LOAD_FAILED))) == [cfg.point("load_retry")]


def test_first_restarts_have_no_backoff():
    p, _, clock = make()
    for i in range(2):
        clock.t = i * 100
        actions = fail_restart(p)
        assert kinds(actions) == ["Capture", "StopApp", "Wait", "StartApp", "Wait"]
        assert waits(actions) == [2.0, 30.0]


def test_restart_backoff_doubles_and_caps():
    p, _, clock = make(recovery_give_up_s=1e9)
    seen = []
    for i in range(8):
        clock.t = i * 100
        actions = fail_restart(p)
        if i >= 2:
            assert kinds(actions) == ["Capture", "StopApp", "Wait", "StartApp", "Wait"]
            seen.append(waits(actions))
    assert seen == [[60.0, 30.0], [120.0, 30.0], [240.0, 30.0], [480.0, 30.0],
                    [900.0, 30.0], [900.0, 30.0]]


def test_load_fail_restart_and_loading_restart_share_one_counter():
    p, _, clock = make(restart_free_count=1, unknown_restart_s=90.0)
    for _ in range(3):
        p.decide(snap(State.LOAD_FAILED))  # 3rd one is restart #1 (free)
    clock.t = 10
    p.decide(snap(State.LOADING))  # starts the loading timer
    clock.t = 200
    actions = p.decide(snap(State.LOADING))  # restart #2: backed off
    assert actions[0].reason == "loading_stuck" and 60.0 in waits(actions)


def test_unknown_restart_in_recover_mode_counts_towards_backoff():
    p, _, clock = make(on_unknown="recover", restart_free_count=0)
    p.decide(snap(State.UNKNOWN))
    clock.t = 100
    actions = p.decide(snap(State.UNKNOWN))
    assert actions[0].reason == "unknown_restart" and 60.0 in waits(actions)


def test_farming_resets_the_restart_counter():
    p, _, clock = make()
    for i in range(3):
        clock.t = i * 100
        fail_restart(p)
    p.decide(snap(State.AUTO_MODE))
    clock.t = 400
    assert waits(fail_restart(p)) == [2.0, 30.0]


def test_gives_up_after_recovery_give_up_s_of_failures():
    p, _, clock = make(recovery_give_up_s=3600.0)
    fail_restart(p)
    clock.t = 3599
    assert not any(isinstance(a, Halt) for a in fail_restart(p))
    clock.t = 3600
    actions = fail_restart(p)
    assert any(isinstance(a, Halt) for a in actions)
    assert "recovery_gave_up" in [a.reason for a in actions if isinstance(a, Capture)]
    assert starts(actions) == 0


def test_failures_with_a_healthy_spell_between_never_give_up():
    p, _, clock = make(recovery_give_up_s=3600.0)
    fail_restart(p)
    clock.t = 3000
    p.decide(snap(State.FARMING))
    clock.t = 6000
    assert not any(isinstance(a, Halt) for a in fail_restart(p))


def test_two_and_a_half_hours_of_failures_neither_halt_nor_hammer_the_game():
    p, _, clock = make()
    start_count = 0
    while clock.t < 2.5 * 3600:
        actions = fail_restart(p)
        assert not any(isinstance(a, Halt) for a in actions)
        start_count += starts(actions)
        clock.t += sum(waits(actions)) + 1.5
    assert 0 < start_count < 20


# ---- the game's idle "continuous mode" blocks quests: quest mode must wake it -------------------

def test_quest_mode_wakes_the_game_from_continuous_mode_with_one_tap():
    p, cfg, _ = make_quest()
    actions = p.decide(snap(State.AUTO_MODE))
    assert taps(actions) == [cfg.point("wake_tap")]
    assert any(isinstance(a, Wait) for a in actions)


def test_wake_tap_is_a_plain_screen_tap_not_a_button():
    from bot.ui_points import DEFAULT_POINTS
    x, y = DEFAULT_POINTS["wake_tap"]
    assert 300 <= x <= 1300 and 150 <= y <= 450  # open field area, away from HUD buttons


def test_other_modes_still_treat_continuous_mode_as_healthy_farming():
    for mode in ("monster", "level"):
        cfg = BotConfig(ldplayer_path=r"D:\LD", mode=mode, farm_monster="x")
        assert Policy(cfg, Clock()).decide(snap(State.AUTO_MODE)) == []


def test_quest_mode_wake_taps_that_never_work_halt_instead_of_looping():
    p, _, _ = make_quest()
    for _ in range(8):
        assert not any(isinstance(a, Halt) for a in p.decide(snap(State.AUTO_MODE)))
    actions = p.decide(snap(State.AUTO_MODE))
    assert any(isinstance(a, Halt) for a in actions) and any(isinstance(a, Capture) for a in actions)


def test_quest_mode_wake_counter_resets_once_the_game_is_awake():
    p, _, _ = make_quest()
    for _ in range(6):
        p.decide(snap(State.AUTO_MODE))
    p.decide(snap(State.FARMING))
    for _ in range(6):
        assert not any(isinstance(a, Halt) for a in p.decide(snap(State.AUTO_MODE)))
