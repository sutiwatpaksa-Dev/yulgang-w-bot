import logging

from bot.brain import StepResult
from bot.states.types import Back, Halt, Snapshot, StartApp, State, StopApp, Tap, Wait
from bot.stats import DISMISS_LABELS, Stats


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def res(state, actions=(), halt=None):
    return StepResult(Snapshot(state), list(actions), halt)


def test_dismiss_labels_are_pinned():
    assert DISMISS_LABELS == frozenset({
        "announcement_close", "quickuse_close", "event_popup_close",
        "quest_detail_close", "map_close"})


def test_death_counted_once_per_episode():
    c = Clock()
    s = Stats(c)
    for st in (State.FARMING, State.DEAD, State.DEAD, State.DEAD, State.FARMING, State.DEAD):
        s.observe(res(st))
        c.t += 1
    assert s.summary()["deaths"] == 2


def test_restarts_popups_loadfails_guide_halts():
    c = Clock()
    s = Stats(c)
    s.observe(res(State.POPUP_QUICKUSE, [Tap(1, 2, "quickuse_close"), Wait(1)]))
    s.observe(res(State.FARMING, [Tap(1, 2, "quest_panel")]))  # not a dismiss
    s.observe(res(State.LOAD_FAILED, [Tap(1, 2, "load_retry")]))
    s.observe(res(State.LOAD_FAILED, [Tap(1, 2, "load_retry")]))
    s.observe(res(State.NOT_RUNNING, [StopApp(), StartApp()]))
    s.observe(res(State.GUIDE_HINT, [Tap(1, 2, "skills_button")]))
    s.observe(res(State.GUIDE_HINT, []))  # no tap -> not a guide tap
    s.observe(res(State.CHALLENGE, [Halt("x")], halt="x"))
    t = s.summary()
    assert t["popups"] == 1
    assert t["restarts"] == 1
    assert t["load_fails"] == 1  # entry only
    assert t["guide_taps"] == 1
    assert t["halts"] == 1


def test_seconds_per_state_credits_previous_state():
    c = Clock()
    s = Stats(c)
    s.observe(res(State.FARMING))
    c.t = 10
    s.observe(res(State.DEAD))
    c.t = 14
    s.observe(res(State.FARMING))
    sec = s.summary()["seconds"]
    assert sec == {"FARMING": 10.0, "DEAD": 4.0}


def test_hourly_flush_logs_once_and_resets(caplog):
    c = Clock()
    s = Stats(c)
    s.observe(res(State.DEAD))
    c.t = 100
    with caplog.at_level(logging.INFO):
        s.maybe_flush()
        assert not [r for r in caplog.records if "STATS" in r.getMessage()]
        c.t = 3600
        s.observe(res(State.FARMING))
        s.maybe_flush()
        s.maybe_flush()  # not due again
    lines = [r.getMessage() for r in caplog.records if "STATS hour=1" in r.getMessage()]
    assert len(lines) == 1 and "'deaths': 1" in lines[0]
    assert s._hour["deaths"] == 0
    assert s.summary()["deaths"] == 1  # totals survive the reset
