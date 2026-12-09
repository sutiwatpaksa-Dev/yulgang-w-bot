"""P3 of the progress watch (docs/progress-watch-design.md §7): a ladder when nothing moves.
No signal for T s: Capture; 2T: Back (FARMING only); 3T: restart the game. Quest mode only,
off by default, never in a dungeon / boss window, at most progress_recover_max_per_h restarts."""
import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.progress import ProgressWatch
from bot.states.policy import Policy
from bot.states.types import Back, Capture, Halt, Snapshot, StartApp, State, StopApp

T = 60.0


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def pol(**kw):
    kw.setdefault("progress_recover", True)
    kw.setdefault("notify_no_signal_s", T)
    kw.setdefault("mode", "quest")
    c = Clock()
    return Policy(BotConfig(ldplayer_path=r"D:\LD", **kw), c), c


def at(p, c, t, state=State.FARMING):
    c.t = t
    return p.decide(Snapshot(state))


def has(actions, cls, reason=None):
    return any(isinstance(a, cls) and (reason is None or getattr(a, "reason", None) == reason)
               for a in actions)


def run_to(p, c, upto, step=5.0, state=State.FARMING):
    out, t = {}, 0.0
    while t <= upto:
        out[t] = at(p, c, t, state)
        t += step
    return out


def test_default_is_off():
    assert BotConfig(ldplayer_path=r"D:\LD").progress_recover is False
    p, c = pol(progress_recover=False)
    acts = run_to(p, c, 400)
    assert not any(has(a, Capture, "no_signal") or has(a, Back) or has(a, StopApp) for a in acts.values())


def test_ladder_capture_then_back_then_restart():
    p, c = pol()
    acts = run_to(p, c, 3 * T + 10)
    cap = [t for t, a in acts.items() if has(a, Capture, "no_signal")]
    back = [t for t, a in acts.items() if has(a, Back)]
    rst = [t for t, a in acts.items() if has(a, StopApp) and has(a, StartApp)]
    assert cap and T <= cap[0] < 2 * T
    assert back and 2 * T <= back[0] < 3 * T
    assert rst and rst[0] >= 3 * T
    assert cap[0] < back[0] < rst[0]
    assert len(cap) == 1 and len(back) == 1


def test_each_rung_fires_once_per_episode():
    p, c = pol()
    acts = run_to(p, c, 3 * T + 60)
    assert sum(has(a, StopApp) for a in acts.values()) == 1


def test_a_signal_resets_the_ladder():
    from bot.vision.exp_box import ExpReading
    from bot.vision.templates import Match
    p, c = pol()
    run_to(p, c, 1.5 * T)  # capture done, back not yet
    c.t = 1.5 * T + 5
    p.decide(Snapshot(State.FARMING, exp=ExpReading(100, None, Match(1, 1, 1.0))))
    acts = {}
    t = c.t
    end = t + 3 * T
    while t < end:
        t += 5
        acts[t] = at(p, c, t)
    assert sum(has(a, Capture, "no_signal") for a in acts.values()) == 1  # a new episode
    assert not any(has(a, Back) for a in list(acts.values())[: int(T / 5)])  # starts from rung 1 again


@pytest.mark.parametrize("mode", ["level", "monster"])
def test_only_quest_mode(mode):
    p, c = pol(mode=mode, farm_monster="x" if mode == "monster" else None)
    acts = run_to(p, c, 4 * T)
    assert not any(has(a, StopApp) or has(a, Back) for a in acts.values())


def test_never_in_a_dungeon_window():
    p, c = pol()
    at(p, c, 0, State.IN_DUNGEON)
    acts = {t: at(p, c, t) for t in range(5, int(4 * T), 5)}  # FARMING right after the dungeon
    assert not any(has(a, StopApp) or has(a, Back) for a in acts.values())


@pytest.mark.parametrize("state", [State.AUTO_MODE, State.LOCK_SCREEN, State.UNKNOWN, State.QI_PAGE])
def test_only_the_farming_screen_is_acted_on(state):
    p, c = pol()
    acts = run_to(p, c, 4 * T, state=state)
    ladder = [a for a in acts.values()
              if any(isinstance(x, Capture) and x.reason.startswith("no_signal") for x in a)]
    assert ladder == []  # the other screens have their own handlers; the ladder never runs there


def test_restart_cap_per_hour_then_halt():
    p, c = pol(progress_recover_max_per_h=1)
    t, restarts, halted = 0.0, 0, False
    while t < 3600 and not halted:
        a = at(p, c, t)
        restarts += has(a, StopApp)
        halted = has(a, Halt)
        t += 5
    assert restarts == 1 and halted


def test_progress_watch_counts_and_resets():
    w = ProgressWatch(BotConfig(ldplayer_path=r"D:\LD", notify_no_signal_s=T))
    for t in (0, 30, 61):
        w.update(Snapshot(State.FARMING), float(t))
    assert w.idle >= T and not w.signalled
    w.update(Snapshot(State.IN_DUNGEON), 70.0)
    assert w.idle == 0 and w.signalled


@pytest.mark.parametrize("line,msg", [
    ("progress_recover: true\nnotify_no_signal_s: 0", "progress_recover"),
    ("progress_recover: 1", "progress_recover"),
    ("progress_recover_max_per_h: 0", "progress_recover_max_per_h"),
    ("progress_recover_max_per_h: 'x'", "progress_recover_max_per_h"),
])
def test_config_rejects(tmp_path, line, msg):
    p = tmp_path / "bot.yaml"
    p.write_text(f"ldplayer_path: 'D:\\LD'\nmode: quest\n{line}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=msg):
        load_config(p)
