"""Config keys of the run log: runlog_enabled, heartbeat_interval_s."""
from pathlib import Path

import pytest

from bot.config import BotConfig, ConfigError, load_config

ROOT = Path(__file__).resolve().parents[1]


def write(tmp_path, extra):
    p = tmp_path / "c.yaml"
    p.write_text("ldplayer_path: 'D:\\LD'\nmode: level\n" + extra, encoding="utf-8")
    return p


def test_defaults():
    cfg = BotConfig(ldplayer_path="x")
    assert cfg.runlog_enabled is True and cfg.heartbeat_interval_s == 60


def test_loads_valid_values(tmp_path):
    cfg = load_config(write(tmp_path, "runlog_enabled: false\nheartbeat_interval_s: 5\n"))
    assert cfg.runlog_enabled is False and cfg.heartbeat_interval_s == 5.0
    assert isinstance(cfg.heartbeat_interval_s, float)


@pytest.mark.parametrize("extra", [
    "runlog_enabled: 1", "runlog_enabled: 'yes'", "heartbeat_interval_s: 0",
    "heartbeat_interval_s: -3", "heartbeat_interval_s: 'x'", "heartbeat_interval_s: true"])
def test_rejects_bad_values(tmp_path, extra):
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, extra + "\n"))


def test_example_config_documents_the_keys():
    text = (ROOT / "config" / "bot.example.yaml").read_text(encoding="utf-8")
    for key in ("runlog_enabled", "heartbeat_interval_s"):
        assert f"# {key}:" in text


def test_new_outputs_are_git_ignored():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    for pat in ("events.jsonl*", "run-summary.json", "diag-*.zip"):
        assert pat in ignore
