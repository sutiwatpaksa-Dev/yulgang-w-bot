"""bot.control.addscreen: add a box phone to configs/control.local.yaml (docs/panel-overview-design.md §5)."""
import pytest
import yaml

from bot.control.addscreen import add_screen, options
from bot.control.config import load_control_config
from tests.test_fleet_common import BASE_BOT

DEVICES = {"SER10", "SER43", "SER44"}


def make(tmp_path):
    (tmp_path / "config").mkdir()
    for n in ("bot.box.local.yaml", "bot.box.example.yaml", "bot.other.yaml"):
        (tmp_path / "config" / n).write_text(BASE_BOT, encoding="utf-8")
    p = tmp_path / "control.local.yaml"
    p.write_text(yaml.safe_dump({"machine_id": "pc", "instances": [
        {"index": 10, "label": "box01", "bot_config": "config/bot.box.local.yaml",
         "adb_serial": "SER10"}]}), encoding="utf-8")
    return load_control_config(p, repo_root=tmp_path), p


def body(**over):
    b = {"index": 43, "label": "box43", "serial": "SER43", "bot_config": "config/bot.box.local.yaml"}
    b.update(over)
    return b


def test_options_lists_only_unregistered_serials_and_box_configs(tmp_path):
    cfg, _ = make(tmp_path)
    o = options(cfg, lambda: DEVICES)
    assert o["serials"] == ["SER43", "SER44"]
    assert o["bot_configs"] == ["config/bot.box.local.yaml"]  # not the example, not other configs
    assert o["next_index"] == 11


def test_options_adb_unreadable(tmp_path):
    cfg, _ = make(tmp_path)

    def boom():
        raise RuntimeError("x")
    assert options(cfg, boom)["serials"] is None


def test_add_writes_a_loadable_config_and_keeps_a_backup(tmp_path):
    cfg, p = make(tmp_path)
    before = p.read_text(encoding="utf-8")
    assert add_screen(cfg, lambda: DEVICES, body()) == (True, None)
    new = load_control_config(p, repo_root=tmp_path)
    spec = new.spec(43)
    assert spec.label == "box43" and spec.adb_serial == "SER43"
    assert spec.modes == ("quest", "level")
    assert (tmp_path / "control.local.yaml.bak").read_text(encoding="utf-8") == before
    assert [s.index for s in new.specs] == [10, 43]


@pytest.mark.parametrize("over,reason", [
    ({"index": 0}, "bad_index"), ({"index": 1}, "bad_index"), ({"index": 5}, "bad_index"),
    ({"index": True}, "bad_index"), ({"index": "43"}, "bad_index"), ({"index": 10}, "index_taken"),
    ({"label": "bad label"}, "bad_label"), ({"label": ""}, "bad_label"), ({"label": "box01"}, "label_taken"),
    ({"serial": "SER99"}, "serial_not_connected"), ({"serial": "SER10"}, "serial_taken"),
    ({"serial": 5}, "bad_serial"),
    ({"bot_config": "config/bot.other.yaml"}, "bad_bot_config"),
    ({"bot_config": "../x.yaml"}, "bad_bot_config"),
    ({"modes": ["sell"]}, "bad_modes"), ({"modes": []}, "bad_modes"), ({"modes": "quest"}, "bad_modes"),
])
def test_refusals_never_touch_the_file(tmp_path, over, reason):
    cfg, p = make(tmp_path)
    before = p.read_text(encoding="utf-8")
    assert add_screen(cfg, lambda: DEVICES, body(**over)) == (False, reason)
    assert p.read_text(encoding="utf-8") == before
    assert not (tmp_path / "control.local.yaml.bak").exists()


def test_unknown_key_and_non_dict(tmp_path):
    cfg, _ = make(tmp_path)
    assert add_screen(cfg, lambda: DEVICES, body(extra=1)) == (False, "bad_request")
    assert add_screen(cfg, lambda: DEVICES, "x") == (False, "bad_request")


def test_adb_unreadable_refuses(tmp_path):
    cfg, p = make(tmp_path)

    def boom():
        raise RuntimeError("x")
    assert add_screen(cfg, boom, body()) == (False, "adb_unavailable")


def test_modes_can_be_chosen(tmp_path):
    cfg, p = make(tmp_path)
    assert add_screen(cfg, lambda: DEVICES, body(modes=["quest"])) == (True, None)
    assert load_control_config(p, repo_root=tmp_path).spec(43).modes == ("quest",)
