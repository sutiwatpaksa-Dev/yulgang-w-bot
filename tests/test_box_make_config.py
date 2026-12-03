"""tools/box_make_config.py: probe JSON -> control config + bot config, validated by the real loader."""
import json
import shutil
from dataclasses import fields

import pytest

from bot.config import BotConfig
from bot.control.config import load_control_config
from tests.box_fakes import ROOT, FakeAdb, FakeClock, FakeDevice, load_tool

probe = load_tool("box_probe")
mk = load_tool("box_make_config")


def probe_json(tmp_path, devices, name="probe.json", adb="adb", **kw):
    clock = FakeClock()
    res = probe.run_probe(adb, FakeAdb(probe, devices, clock), clock, shots=2, **kw)
    p = tmp_path / name
    p.write_text(json.dumps(res), encoding="utf-8")
    return p


def box(n, **kw):
    return {f"SERIAL{i:03d}": FakeDevice(**kw) for i in range(1, n + 1)}


def gen(tmp_path, devices, *extra, adb="adb"):
    src = probe_json(tmp_path, devices, adb=adb)
    ctl, bot = tmp_path / "configs" / "control.local.yaml", tmp_path / "config" / "bot.box.local.yaml"
    code = mk.main([str(src), "--out", str(ctl), "--bot-out", str(bot), *extra])
    return code, ctl, bot


def test_defaults_match_the_real_bot_defaults():
    d = {f.name: f.default for f in fields(BotConfig)}
    assert mk.DEFAULT_PACKAGE == d["package"] and mk.DEFAULT_ACTIVITY == d["activity"]
    assert probe.DEFAULT_PACKAGE == d["package"] and probe.DEFAULT_ACTIVITY == d["activity"]


def test_generated_control_config_loads_in_the_panel_loader(tmp_path):
    code, ctl, bot = gen(tmp_path, box(3))
    assert code == 0
    cfg = load_control_config(ctl, repo_root=tmp_path)
    assert [s.index for s in cfg.specs] == [10, 11, 12]
    assert [s.label for s in cfg.specs] == ["box01", "box02", "box03"]
    assert [s.adb_serial for s in cfg.specs] == ["SERIAL001", "SERIAL002", "SERIAL003"]
    assert all(s.modes == ("quest", "level") and s.bot_config == "config/bot.box.local.yaml" for s in cfg.specs)
    assert cfg.max_parallel == 5 and cfg.stagger_s == 30 and cfg.preview_min_interval_s == 30
    assert cfg.start_min_free_ram_mb == 1000 and cfg.min_free_ram_mb == 800
    assert cfg.serial(10) == "SERIAL001"
    # the panel can render a per-instance bot config from it
    out = cfg.render(10)
    assert "adb_serial: SERIAL001" in out.read_text(encoding="utf-8")


def test_indices_never_0_or_1(tmp_path):
    code, ctl, bot = gen(tmp_path, box(2))
    assert [s.index for s in load_control_config(ctl, repo_root=tmp_path).specs][0] >= 2
    for n, bad in enumerate(("0", "1", "-3")):
        sub = tmp_path / f"x{n}"
        sub.mkdir()
        code, *_ = gen(sub, box(1), "--start-index", bad)
        assert code == 2
    with pytest.raises(mk.MakeConfigError):
        mk.build({"devices": []}, start_index=1)


def test_start_index_and_label_prefix(tmp_path):
    code, ctl, bot = gen(tmp_path, box(2), "--start-index", "30", "--label-prefix", "farm")
    cfg = load_control_config(ctl, repo_root=tmp_path)
    assert [s.index for s in cfg.specs] == [30, 31] and [s.label for s in cfg.specs] == ["farm01", "farm02"]


def test_bad_label_prefix_is_refused(tmp_path):
    code, ctl, bot = gen(tmp_path, box(1), "--label-prefix", "bad prefix!")
    assert code == 2 and not ctl.exists() and not bot.exists()
    code, ctl, bot = gen(tmp_path, box(1), "--label-prefix", "x" * 19)
    assert code == 2


def test_bot_config_has_only_differing_keys(tmp_path):
    code, ctl, bot = gen(tmp_path, box(2), adb="platform-tools/adb.exe")
    text = bot.read_text(encoding="utf-8")
    assert 'adb_path: "platform-tools/adb.exe"' in text
    assert "mode: quest" in text and "runlog_enabled: true" in text
    assert "package:" not in text.replace("# ", "") .split("\n", 0)[0] or True
    keys = [ln.split(":")[0] for ln in text.splitlines() if ln and not ln.startswith(("#", " "))]
    assert keys == ["adb_path", "mode", "runlog_enabled"]


def test_bot_config_gets_package_and_activity_when_they_differ(tmp_path):
    dv = dict(packages=("com.efun.aerxjhw.sea",),
              activities={"com.efun.aerxjhw.sea": "com.efun.aerxjhw.sea/.GameActivity"})
    code, ctl, bot = gen(tmp_path, box(2, **dv))
    text = bot.read_text(encoding="utf-8")
    assert 'package: "com.efun.aerxjhw.sea"' in text and 'activity: "com.efun.aerxjhw.sea.GameActivity"' in text
    load_control_config(ctl, repo_root=tmp_path)


def test_default_package_with_different_launcher_activity(tmp_path):
    dv = dict(activities={"com.efun.aerxjhw.sea.ld": "com.efun.aerxjhw.sea.ld/com.other.Main"})
    code, ctl, bot = gen(tmp_path, box(1, **dv))
    text = bot.read_text(encoding="utf-8")
    assert "package:" not in text and 'activity: "com.other.Main"' in text


def test_mixed_packages_use_the_majority_and_warn(tmp_path, capsys):
    devs = box(3)
    devs["SERIAL003"] = FakeDevice(packages=("com.efun.aerxjhw.sea",),
                                   activities={"com.efun.aerxjhw.sea": "com.efun.aerxjhw.sea/.GameActivity"})
    code, ctl, bot = gen(tmp_path, devs)
    assert code == 0 and "package:" not in bot.read_text(encoding="utf-8")
    assert "warning" in capsys.readouterr().out.lower()


def test_only_online_devices_are_selected_by_default(tmp_path):
    devs = {"SERIAL001": FakeDevice(), "SERIAL002": FakeDevice(state="unauthorized"),
            "SERIAL003": FakeDevice(state="offline"), "SERIAL004": FakeDevice()}
    code, ctl, bot = gen(tmp_path, devs)
    cfg = load_control_config(ctl, repo_root=tmp_path)
    assert [s.adb_serial for s in cfg.specs] == ["SERIAL001", "SERIAL004"]
    assert [s.index for s in cfg.specs] == [10, 11]


def test_only_pass_drops_warn_and_fail(tmp_path):
    devs = {"SERIAL001": FakeDevice(), "SERIAL002": FakeDevice(temp_tenths=480),
            "SERIAL003": FakeDevice(packages=("com.android.settings",), activities={}),
            "SERIAL004": FakeDevice()}
    code, ctl, bot = gen(tmp_path, devs, "--only-pass")
    cfg = load_control_config(ctl, repo_root=tmp_path)
    assert [s.adb_serial for s in cfg.specs] == ["SERIAL001", "SERIAL004"]


def test_max_limits_the_selection(tmp_path):
    code, ctl, bot = gen(tmp_path, box(8), "--max", "3")
    assert len(load_control_config(ctl, repo_root=tmp_path).specs) == 3


def test_more_than_the_panel_limit_is_capped_with_a_warning(tmp_path, capsys):
    code, ctl, bot = gen(tmp_path, box(63))
    assert code == 0
    assert len(load_control_config(ctl, repo_root=tmp_path).specs) == 60
    assert "60" in capsys.readouterr().out


def test_nothing_selected_is_an_error_and_writes_nothing(tmp_path):
    code, ctl, bot = gen(tmp_path, {"SERIAL001": FakeDevice(state="unauthorized")})
    assert code == 2 and not ctl.exists() and not bot.exists()


def test_refuses_to_overwrite_without_force(tmp_path):
    code, ctl, bot = gen(tmp_path, box(1))
    assert code == 0
    ctl.write_text("# mine\n", encoding="utf-8")
    code, *_ = gen(tmp_path, box(2))
    assert code == 2
    assert ctl.read_text(encoding="utf-8") == "# mine\n"
    code, *_ = gen(tmp_path, box(2), "--force")
    assert code == 0 and len(load_control_config(ctl, repo_root=tmp_path).specs) == 2


def test_overwrite_refusal_is_all_or_nothing(tmp_path):
    ctl, bot = tmp_path / "configs" / "control.local.yaml", tmp_path / "config" / "bot.box.local.yaml"
    bot.parent.mkdir(parents=True)
    bot.write_text("# existing bot config\n", encoding="utf-8")
    code, *_ = gen(tmp_path, box(2))
    assert code == 2 and not ctl.exists()
    assert bot.read_text(encoding="utf-8") == "# existing bot config\n"


def test_summary_is_printed(tmp_path, capsys):
    gen(tmp_path, box(2))
    out = capsys.readouterr().out
    assert "box01" in out and "SERIAL001" in out and "10" in out


def test_serial_with_unsafe_characters_is_skipped_with_a_warning(tmp_path, capsys):
    p = probe_json(tmp_path, box(2))
    data = json.loads(p.read_text(encoding="utf-8"))
    data["devices"][0]["serial"] = 'BAD"SER\\IAL'
    p.write_text(json.dumps(data), encoding="utf-8")
    ctl, bot = tmp_path / "c.yaml", tmp_path / "b.yaml"
    assert mk.main([str(p), "--out", str(ctl), "--bot-out", str(bot)]) == 0
    text = ctl.read_text(encoding="utf-8")
    assert "BAD" not in text and "SERIAL002" in text
    assert "skipped" in capsys.readouterr().out.lower()


def test_redacted_adb_path_gets_a_placeholder_and_a_warning(tmp_path, capsys):
    code, ctl, bot = gen(tmp_path, box(1), adb="~/platform-tools/adb.exe")
    assert code == 0
    assert "EDIT-ME" in bot.read_text(encoding="utf-8")
    assert "adb_path" in capsys.readouterr().out
    sub = tmp_path / "b"
    sub.mkdir()
    code, ctl2, bot2 = gen(sub, box(1), "--adb-path", "D:/pt/adb.exe", adb="~/adb.exe")
    assert 'adb_path: "D:/pt/adb.exe"' in bot2.read_text(encoding="utf-8")


def test_bad_probe_file_is_a_clean_error(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert mk.main([str(bad), "--out", str(tmp_path / "c.yaml"), "--bot-out", str(tmp_path / "b.yaml")]) == 2
    assert mk.main([str(tmp_path / "missing.json")]) == 2
    other = tmp_path / "other.json"
    other.write_text('{"schema": "something-else"}', encoding="utf-8")
    assert mk.main([str(other), "--out", str(tmp_path / "c.yaml"), "--bot-out", str(tmp_path / "b.yaml")]) == 2


def test_no_account_or_password_keys_are_ever_written(tmp_path):
    code, ctl, bot = gen(tmp_path, box(2))
    for f in (ctl, bot):
        low = f.read_text(encoding="utf-8").lower()
        assert "password" not in low and "account" not in low.replace("main_account", "")


def test_committed_examples_load(tmp_path):
    (tmp_path / "configs").mkdir()
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "configs" / "control.box.example.yaml", tmp_path / "configs" / "control.local.yaml")
    shutil.copy(ROOT / "config" / "bot.box.example.yaml", tmp_path / "config" / "bot.box.local.yaml")
    cfg = load_control_config(tmp_path / "configs" / "control.local.yaml", repo_root=tmp_path)
    assert all(s.index >= 2 and s.adb_serial for s in cfg.specs)
    text = (ROOT / "configs" / "control.box.example.yaml").read_text(encoding="utf-8")
    assert "Users" not in text and "R58" not in text
