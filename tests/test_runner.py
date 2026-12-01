import logging
from pathlib import Path

import pytest

from bot import runner
from bot.brain import StepResult
from bot.config import ConfigError
from bot.driver.adb import DriverError
from bot.states.types import Halt, Snapshot, State, StopApp, Tap, Wait

CFG_TEXT = "ldplayer_path: 'D:\\SECRETPLACE\\LD'\nmode: level\n"


@pytest.fixture
def cfg_file(tmp_path):
    p = tmp_path / "SECRETDIR" / "bot.yaml"
    p.parent.mkdir()
    p.write_text(CFG_TEXT, encoding="utf-8")
    return p


class FakeBrain:
    def __init__(self, reason=None, results=(), exc=None):
        self.reason, self.results, self.exc = reason, results, exc

    def run(self, should_stop=None, on_step=None):
        for r in self.results:
            if on_step:
                on_step(r)
        if self.exc:
            raise self.exc
        return self.reason


def run_main(cfg_file, tmp_path, brain=None, build_exc=None, extra=()):
    def build(cfg, stopper, clock):
        if build_exc:
            raise build_exc
        return brain

    return runner.main(["--config", str(cfg_file), "--log-dir", str(tmp_path / "logs"),
                        "--capture-dir", str(tmp_path / "cap"), *extra], build=build)


def test_halt_exits_1_and_prints_reason_once(cfg_file, tmp_path, capsys):
    code = run_main(cfg_file, tmp_path, FakeBrain("death loop"))
    assert code == 1
    assert capsys.readouterr().err.count("HALT: death loop") == 1


def test_driver_failure_reason_exits_2(cfg_file, tmp_path):
    assert run_main(cfg_file, tmp_path, FakeBrain("driver failure: adb dead")) == 2


def test_driver_error_raised_exits_2(cfg_file, tmp_path):
    assert run_main(cfg_file, tmp_path, build_exc=DriverError("no adb")) == 2


def test_bad_config_exits_3(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("nonsense_key: 1\n", encoding="utf-8")
    assert run_main(bad, tmp_path, FakeBrain()) == 3
    assert "unknown key" in capsys.readouterr().err


def test_missing_config_exits_3(tmp_path):
    assert run_main(tmp_path / "nope.yaml", tmp_path, FakeBrain()) == 3


def test_stop_exits_0(cfg_file, tmp_path):
    assert run_main(cfg_file, tmp_path, FakeBrain(None)) == 0


def test_log_file_has_no_config_paths_or_contents(cfg_file, tmp_path):
    res = StepResult(Snapshot(State.FARMING, app="pkg", hp=0.5, mp=0.2), [], None)
    run_main(cfg_file, tmp_path, FakeBrain("death loop", [res]))
    log = (tmp_path / "logs" / "bot.log").read_text(encoding="utf-8")
    assert "death loop" in log and "FARMING" in log
    for needle in ("SECRETDIR", "SECRETPLACE", "bot.yaml", str(tmp_path)):
        assert needle not in log


def test_log_has_exit_summary(cfg_file, tmp_path):
    res = StepResult(Snapshot(State.FARMING, app="pkg", hp=0.5, mp=0.2), [], None)
    run_main(cfg_file, tmp_path, FakeBrain("death loop", [res]))
    log = (tmp_path / "logs" / "bot.log").read_text(encoding="utf-8")
    assert "halt: death loop" in log and "hp=0.5" in log and "exit=1" in log
    assert "run_seconds=" in log


def test_relative_paths_resolve_against_repo_root():
    root = Path(runner.__file__).resolve().parents[1]
    assert runner.resolve_path("logs") == root / "logs"
    assert runner.resolve_path("/abs/x") == Path("/abs/x")


def test_step_logger_logs_only_changes_and_actions(caplog):
    sl = runner.StepLogger()
    farm = StepResult(Snapshot(State.FARMING), [], None)
    with caplog.at_level(logging.INFO, logger="bot"):
        sl.observe(farm)
        sl.observe(farm)
        sl.observe(farm)
        sl.observe(StepResult(Snapshot(State.FARMING), [Tap(1, 2, "quest_panel"), Wait(2.0)], None))
        sl.observe(StepResult(Snapshot(State.DEAD), [], None))
    msgs = [r.getMessage() for r in caplog.records]
    assert len(msgs) == 3
    assert "FARMING" in msgs[0]
    assert "label='quest_panel'" in msgs[1]
    assert "FARMING -> DEAD" in msgs[2]


def test_step_logger_does_not_log_stopapp_silently(caplog):
    sl = runner.StepLogger()
    with caplog.at_level(logging.INFO, logger="bot"):
        sl.observe(StepResult(Snapshot(State.NOT_RUNNING), [StopApp()], None))
    assert any("StopApp" in r.getMessage() for r in caplog.records)
