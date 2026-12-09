"""P1 of the progress watch (docs/progress-watch-design.md): an alert when nothing real moved for
notify_no_signal_s, whatever the screen names say. Signals: EXP/min > 0, dungeon / boss fight.
Cinematics, loading and out-of-game screens pause the count."""
import pytest

from bot.brain import StepResult
from bot.config import BotConfig, ConfigError, load_config
from bot.notify import EventDeriver, public_text
from bot.states.types import Snapshot, State
from bot.vision.exp_box import ExpReading
from bot.vision.templates import Match


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def cfg(**kw):
    kw.setdefault("notify_no_progress_s", 0)  # the older alerts are not under test here
    kw.setdefault("notify_state_stuck_s", 0)
    kw.setdefault("notify_stall_s", 0)
    return BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw)


def res(state, exp=None):
    e = None if exp is None else ExpReading(exp, None, Match(1, 1, 1.0))
    return StepResult(Snapshot(state, exp=e), [], None)


def run(d, clock, points):
    """points: (t, state, exp or None) -> list of (t, [event kinds])"""
    out = []
    for t, st, ex in points:
        clock.t = t
        out.append((t, [e.kind for e in d.observe(res(st, ex))]))
    return out


def fired(got):
    return [t for t, k in got if "no_signal" in k]


def test_default_is_five_minutes():
    assert cfg().notify_no_signal_s == 300


def test_the_wake_lock_loop_of_2026_12_08_alerts_once_at_300s():
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    loop = [State.FARMING, State.AUTO_MODE, State.LOCK_SCREEN]
    pts = [(t, loop[(t // 7) % 3], None) for t in range(0, 700, 7)]  # no EXP, state flips every step
    got = run(d, clock, pts)
    assert len(fired(got)) == 1 and 300 <= fired(got)[0] < 310


def test_alert_carries_seconds_and_state():
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    run(d, clock, [(0, State.FARMING, None)])
    clock.t = 305
    (ev,) = d.observe(res(State.AUTO_MODE))
    assert ev.kind == "no_signal" and ev.state == "AUTO_MODE" and 300 <= ev.n <= 305
    assert "n=" in public_text(ev) and "state=AUTO_MODE" in public_text(ev)


def test_exp_above_zero_resets_the_count_and_rearms():
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    got = run(d, clock, [(0, State.FARMING, None), (250, State.FARMING, 120),
                         (500, State.FARMING, None), (549, State.FARMING, None),
                         (551, State.FARMING, None)])
    assert fired(got) == [551]  # 250 + 300 = 550
    got2 = run(d, clock, [(560, State.FARMING, 90), (800, State.FARMING, None),
                          (1000, State.FARMING, None)])
    assert fired(got2) == [1000]  # re-armed: 300 s counted again from the signal at 560


def test_exp_zero_is_not_a_signal():
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    got = run(d, clock, [(0, State.FARMING, 0), (200, State.FARMING, 0), (301, State.FARMING, 0)])
    assert fired(got) == [301]


@pytest.mark.parametrize("state", [State.IN_DUNGEON, State.IN_BOSS_FIGHT])
def test_dungeon_and_boss_are_signals(state):
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    got = run(d, clock, [(0, state, None), (400, state, None), (900, state, None)])
    assert fired(got) == []


@pytest.mark.parametrize("state", [State.CUTSCENE, State.CHAPTER_TITLE, State.LOADING,
                                   State.TAP_TO_CONTINUE])
def test_cinematics_and_loading_pause_the_count(state):
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    got = run(d, clock, [(0, State.FARMING, None), (200, State.FARMING, None),
                         (300, state, None), (900, state, None), (1000, state, None)])
    assert fired(got) == []
    got = run(d, clock, [(1001, State.FARMING, None), (1099, State.FARMING, None),
                         (1101, State.FARMING, None)])  # 200 s were used before the pause; the pause itself counted nothing
    assert fired(got) == [1101]


@pytest.mark.parametrize("state", [State.NOT_RUNNING, State.LOGIN_ENTER, State.CHAR_SELECT,
                                   State.DISCONNECTED])
def test_out_of_game_screens_never_count(state):
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    got = run(d, clock, [(0, state, None), (400, state, None), (2000, state, None)])
    assert fired(got) == []


def test_zero_turns_it_off():
    clock = Clock()
    d = EventDeriver(cfg(notify_no_signal_s=0), clock)
    got = run(d, clock, [(0, State.FARMING, None), (5000, State.FARMING, None)])
    assert fired(got) == []


def _load(tmp_path, line):
    p = tmp_path / "bot.yaml"
    p.write_text(f"ldplayer_path: 'D:\\LD'\nmode: quest\n{line}\n", encoding="utf-8")
    return load_config(p)


@pytest.mark.parametrize("bad", ["59", "-1", "'x'"])
def test_config_rejects_bad_values(tmp_path, bad):
    with pytest.raises(ConfigError, match="notify_no_signal_s"):
        _load(tmp_path, f"notify_no_signal_s: {bad}")


def test_config_accepts_zero_and_sixty(tmp_path):
    assert _load(tmp_path, "notify_no_signal_s: 0").notify_no_signal_s == 0
    assert _load(tmp_path, "notify_no_signal_s: 60").notify_no_signal_s == 60
