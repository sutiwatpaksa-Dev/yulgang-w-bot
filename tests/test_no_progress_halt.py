"""A bot that is in game but never reaches farming / dungeon / boss for no_progress_halt_s stops (C4):
2026-12-11 two bots tapped an empty enhance-list spot for 3.6 h and only a single alert was sent."""
import pytest

from bot.config import BotConfig, ConfigError, load_config
from bot.states.policy import Policy
from bot.states.types import Capture, Halt, Snapshot, State


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def mk(**kw):
    c = Clock()
    return Policy(BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw), c), c


def halted(out):
    return any(isinstance(a, Halt) for a in out)


def test_halts_after_the_limit_without_a_progress_screen():
    p, c = mk(no_progress_halt_s=600)
    p.decide(Snapshot(State.FARMING))
    c.t = 599
    assert not halted(p.decide(Snapshot(State.ENHANCE_PAGE)))
    c.t = 601
    out = p.decide(Snapshot(State.ENHANCE_PAGE))
    assert halted(out) and any(isinstance(a, Capture) for a in out)


def test_farming_dungeon_boss_reset_the_clock():
    p, c = mk(no_progress_halt_s=600)
    for st in (State.FARMING, State.AUTO_MODE, State.IN_DUNGEON, State.IN_BOSS_FIGHT):
        c.t += 590
        assert not halted(p.decide(Snapshot(st)))
        c.t += 590
        assert not halted(p.decide(Snapshot(State.ENHANCE_PAGE)))


def test_an_offline_episode_does_not_count():
    p, c = mk(no_progress_halt_s=600)
    p.decide(Snapshot(State.FARMING))
    c.t = 5000
    assert not halted(p.decide(Snapshot(State.DISCONNECTED)))
    c.t = 5100
    assert not halted(p.decide(Snapshot(State.ENHANCE_PAGE)))  # the clock restarted when the game came back


def test_game_down_screens_do_not_count():
    p, c = mk(no_progress_halt_s=600)
    p.decide(Snapshot(State.FARMING))
    for st in (State.LOAD_FAILED, State.NOT_RUNNING, State.LOGIN_ENTER):
        c.t += 5000
        assert not halted(p.decide(Snapshot(st)))


def test_zero_turns_it_off():
    p, c = mk(no_progress_halt_s=0)
    p.decide(Snapshot(State.FARMING))
    c.t = 10 ** 6
    assert not halted(p.decide(Snapshot(State.ENHANCE_PAGE)))


def test_config_value_is_validated(tmp_path):
    f = tmp_path / "bot.yaml"
    f.write_text("ldplayer_path: 'D:\\LD'\nmode: quest\nno_progress_halt_s: 30\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(f)
    f.write_text("ldplayer_path: 'D:\\LD'\nmode: quest\nno_progress_halt_s: 0\n", encoding="utf-8")
    assert load_config(f).no_progress_halt_s == 0
    f.write_text("ldplayer_path: 'D:\\LD'\nmode: quest\n", encoding="utf-8")
    assert load_config(f).no_progress_halt_s == 3600.0
