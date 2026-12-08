"""LevelFarm component (P1): same behaviour as the old Policy._on_bot_page, now standalone."""
from bot.config import BotConfig
from bot.states.types import Capture, Halt, Snapshot, State, Tap
from bot.tasks.level_farm import GO_DX, GO_DY, TOTAL_MAX, TRIES_PER_VISIT, LevelFarm
from bot.vision.templates import Match

TAG = Match(1291, 286, 0.8, 58, 33)
CLOSE = Match(1318, 135, 0.9)


def lf(**kw):
    return LevelFarm(BotConfig(ldplayer_path=r"D:\LD", mode="level", **kw))


def snap(**m):
    return Snapshot(State.BOT_PAGE, matches=m)


def test_taps_from_the_tag_then_closes_after_the_visit_cap():
    c = lf()
    s = snap(green_tag=TAG, bot_page_close=CLOSE)
    for _ in range(TRIES_PER_VISIT):
        t = [a for a in c.on_page(s) if isinstance(a, Tap)]
        assert [(x.x, x.y) for x in t] == [(TAG.x + GO_DX, TAG.y + GO_DY)]
    t = [a for a in c.on_page(s) if isinstance(a, Tap)]
    assert [(x.x, x.y) for x in t] == [(CLOSE.x, CLOSE.y)]


def test_leave_resets_the_visit_but_not_the_run_total():
    c = lf()
    s = snap(green_tag=TAG, bot_page_close=CLOSE)
    halted = False
    for _ in range(TOTAL_MAX + 2):
        c.leave()
        a = c.on_page(s)
        if any(isinstance(x, Halt) for x in a):
            halted = any(isinstance(x, Capture) for x in a)
            break
    assert halted


# ---- P2: open the page from the HUD label (level mode only) ----
from bot.states.policy import Policy  # noqa: E402

ICON = Match(1116, 77, 0.95)


def farming(**m):
    return Snapshot(State.FARMING, matches=m)


def policy(mode):
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode=mode), lambda: 0.0)


def test_level_mode_opens_the_page_from_the_matched_icon_only_while_unseen():
    p = policy("level")
    a = p.decide(farming(hud_bot_icon=ICON))
    assert [(t.x, t.y, t.label) for t in a if isinstance(t, Tap)] == [(1116, 52, "bot_open")]
    p.decide(Snapshot(State.BOT_PAGE, matches={}))
    p.decide(farming())
    assert not [t for t in p.decide(farming(hud_bot_icon=ICON)) if isinstance(t, Tap)]


def test_no_icon_match_no_tap_and_other_modes_never_open():
    assert policy("level").decide(farming()) == []
    for mode in ("monster",):
        assert not [t for t in policy(mode).decide(farming(hud_bot_icon=ICON)) if isinstance(t, Tap)]


def test_task_off_never_opens():
    p = Policy(BotConfig(ldplayer_path=r"D:\LD", mode="level", tasks={"bot_page": False}), lambda: 0.0)
    assert not [t for t in p.decide(farming(hud_bot_icon=ICON)) if isinstance(t, Tap)]


# ---- P3: confirmed level + re-check on level-up ----
from bot.tasks.level_farm import LevelTracker  # noqa: E402


def test_tracker_needs_three_reads_first_then_two_and_ignores_jumps_and_drops():
    t = LevelTracker()
    assert [t.update(25), t.update(25), t.update(25)] == [None, None, 25]
    assert t.update(26) == 25 and t.update(26) == 26
    assert t.update(40) == 26 and t.update(40) == 26      # +14: misread, never confirmed
    assert t.update(20) == 26 and t.update(20) == 26      # a drop: misread
    assert t.update(None) == 26
    assert t.update(27) == 26 and t.update(28) == 26 and t.update(28) == 28  # flicker resets


def _fs(level, icon=True):
    return Snapshot(State.FARMING, level=level, matches={"hud_bot_icon": ICON} if icon else {})


def _opens(p, snap, n=1):
    return sum(bool([t for t in p.decide(snap) if isinstance(t, Tap)]) for _ in range(n))


def _visit(p, level):
    p.decide(Snapshot(State.BOT_PAGE, matches={"green_tag": TAG, "bot_page_close": CLOSE}))
    p.decide(_fs(level, icon=False))


def test_reopens_after_a_confirmed_level_up_and_not_before():
    p = policy("level")
    for _ in range(3):
        p.decide(_fs(25, icon=False))            # level confirmed, nothing opened yet (no icon)
    assert _opens(p, _fs(25)) == 1               # stale: never chosen
    _visit(p, 25)
    assert _opens(p, _fs(25), 3) == 0            # chosen at 25: leave it alone
    p.decide(_fs(26, icon=False))                # one read of 26 is not enough
    assert _opens(p, _fs(25), 1) == 0
    p.decide(_fs(26, icon=False))
    assert _opens(p, _fs(26)) == 1               # confirmed 26: choose again
    _visit(p, 26)
    assert _opens(p, _fs(26), 3) == 0


def test_a_page_that_never_opens_is_tried_twice_per_level():
    p = policy("level")
    for _ in range(3):
        p.decide(_fs(25, icon=False))
    assert _opens(p, _fs(25), 6) == 2


def test_unreadable_level_opens_once_only():
    p = policy("level")
    assert _opens(p, _fs(None), 5) == 1


def test_level_mode_works_through_a_guide_bubble_other_modes_ignore_it():
    s = Snapshot(State.GUIDE_HINT, level=None, matches={"hud_bot_icon": ICON, "guide_bubble": Match(1380, 60, 0.9)})
    assert [t.label for t in policy("level").decide(s) if isinstance(t, Tap)] == ["bot_open"]
    assert policy("monster").decide(s) == []


def test_a_spot_chosen_before_the_level_was_confirmed_is_not_chosen_again_at_that_level():
    p = policy("level")
    assert _opens(p, _fs(None)) == 1
    _visit(p, None)                                # page visited, level still unconfirmed
    for _ in range(3):
        p.decide(_fs(29, icon=False))              # level becomes known
    assert _opens(p, _fs(29), 3) == 0
    for _ in range(2):
        p.decide(_fs(30, icon=False))
    assert _opens(p, _fs(30)) == 1                 # a real level-up still re-chooses
