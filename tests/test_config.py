import textwrap

import pytest

from bot.config import BotConfig, ConfigError, load_config


def write(tmp_path, text):
    p = tmp_path / "bot.yaml"
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


MINIMAL = """
    ldplayer_path: 'D:\\LDPlayer\\LDPlayer9'
    mode: monster
    farm_monster: หมูป่า
"""


def test_minimal_config_gets_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert isinstance(cfg, BotConfig)
    assert cfg.revive_mode == "revive_spawn"  # D10 default
    assert cfg.adb_port == 5555
    assert cfg.serial == "127.0.0.1:5555"
    assert cfg.package == "com.efun.aerxjhw.sea.ld"
    assert cfg.reference_resolution == (1600, 900)
    assert cfg.farm_monster == "หมูป่า"


def test_adb_path_defaults_from_ldplayer_path_and_can_be_overridden(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert cfg.adb_path.endswith("adb.exe")
    assert "LDPlayer9" in cfg.adb_path
    cfg2 = load_config(write(tmp_path, MINIMAL + "    adb_path: 'C:\\x\\adb.exe'\n"))
    assert cfg2.adb_path == "C:\\x\\adb.exe"


def test_missing_required_value_is_reported_by_name(tmp_path):
    with pytest.raises(ConfigError, match="ldplayer_path"):
        load_config(write(tmp_path, "mode: level\n"))


def test_monster_mode_requires_farm_monster(tmp_path):
    with pytest.raises(ConfigError, match="farm_monster"):
        load_config(write(tmp_path, "ldplayer_path: 'D:\\\\LD'\nmode: monster\n"))


def test_level_mode_does_not_require_farm_monster(tmp_path):
    cfg = load_config(write(tmp_path, "ldplayer_path: 'D:\\\\LD'\nmode: level\n"))
    assert cfg.mode == "level"
    assert cfg.farm_monster is None


@pytest.mark.parametrize("bad", ["fly", "", "Monster"])
def test_unknown_mode_rejected(tmp_path, bad):
    with pytest.raises(ConfigError, match="mode"):
        load_config(write(tmp_path, f"ldplayer_path: 'D:\\\\LD'\nmode: '{bad}'\n"))


def test_unknown_revive_mode_rejected(tmp_path):
    with pytest.raises(ConfigError, match="revive_mode"):
        load_config(write(tmp_path, MINIMAL + "    revive_mode: teleport\n"))


@pytest.mark.parametrize("mode", ["revive_spawn", "revive_in_place", "revive_in_place_free"])
def test_all_documented_revive_modes_accepted(tmp_path, mode):
    cfg = load_config(write(tmp_path, MINIMAL + f"    revive_mode: {mode}\n"))
    assert cfg.revive_mode == mode


def test_wrong_type_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="adb_port"):
        load_config(write(tmp_path, MINIMAL + "    adb_port: abc\n"))


def test_unknown_key_is_rejected_to_catch_typos(tmp_path):
    with pytest.raises(ConfigError, match="revive_mod"):
        load_config(write(tmp_path, MINIMAL + "    revive_mod: revive_spawn\n"))


def test_non_positive_numbers_rejected(tmp_path):
    with pytest.raises(ConfigError, match="poll_interval_s"):
        load_config(write(tmp_path, MINIMAL + "    poll_interval_s: 0\n"))


def test_hp_low_ratio_must_be_between_0_and_1(tmp_path):
    with pytest.raises(ConfigError, match="hp_low_ratio"):
        load_config(write(tmp_path, MINIMAL + "    hp_low_ratio: 1.5\n"))


def test_empty_or_non_mapping_file_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, ""))
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, "- a\n- b\n"))


def test_missing_file_raises_config_error(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_driver_settings_have_safe_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert cfg.ldplayer_index == 0
    assert cfg.adb_timeout_s == 15.0
    assert cfg.boot_timeout_s == 120.0


@pytest.mark.parametrize("key", ["adb_timeout_s", "boot_timeout_s", "ldplayer_index"])
def test_driver_settings_validated(tmp_path, key):
    with pytest.raises(ConfigError, match=key):
        load_config(write(tmp_path, MINIMAL + f"    {key}: -1\n"))


def test_ui_points_default_and_override(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert cfg.point("revive_spawn") == (945, 703)
    cfg2 = load_config(write(tmp_path, MINIMAL + "    points:\n      revive_spawn: [950, 710]\n"))
    assert cfg2.point("revive_spawn") == (950, 710)
    assert cfg2.point("announcement_close") == (1320, 135)  # untouched default


def test_ui_points_unknown_name_and_bad_shape_rejected(tmp_path):
    with pytest.raises(ConfigError, match="points"):
        load_config(write(tmp_path, MINIMAL + "    points:\n      revive_spwan: [1, 2]\n"))
    with pytest.raises(ConfigError, match="points"):
        load_config(write(tmp_path, MINIMAL + "    points:\n      revive_spawn: [1]\n"))


def test_recovery_timing_defaults_and_validation(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert (cfg.unknown_back_s, cfg.unknown_restart_s, cfg.map_open_max_s) == (20.0, 90.0, 15.0)
    with pytest.raises(ConfigError, match="unknown_restart_s"):
        load_config(write(tmp_path, MINIMAL + "    unknown_restart_s: 5\n"))  # must exceed back_s


def test_quest_mode_settings(tmp_path):
    cfg = load_config(write(tmp_path, "ldplayer_path: 'D:\\LD'\nmode: quest\n"))
    assert cfg.mode == "quest" and cfg.farm_monster is None
    assert cfg.quest_tap_interval_s == 15.0
    assert cfg.point("quest_panel") == (200, 235)
    assert cfg.point("quest_follow") == (1350, 705)
    assert cfg.point("quest_detail_close") == (1510, 128)
    assert cfg.point("boss_accept") == (1245, 620)
    assert cfg.point("boss_cancel") == (1245, 690)
    with pytest.raises(ConfigError, match="quest_tap_interval_s"):
        load_config(write(tmp_path, MINIMAL + "    quest_tap_interval_s: 0\n"))


def test_guide_max_repeats_default_and_validation(tmp_path):
    assert load_config(write(tmp_path, MINIMAL)).guide_max_repeats == 12
    with pytest.raises(ConfigError, match="guide_max_repeats"):
        load_config(write(tmp_path, MINIMAL + "    guide_max_repeats: 0\n"))


def test_on_unknown_setting(tmp_path):
    assert load_config(write(tmp_path, MINIMAL)).on_unknown == "halt"
    assert load_config(write(tmp_path, MINIMAL + "    on_unknown: recover\n")).on_unknown == "recover"
    with pytest.raises(ConfigError, match="on_unknown"):
        load_config(write(tmp_path, MINIMAL + "    on_unknown: ignore\n"))
    with pytest.raises(ConfigError, match="unknown_halt_s"):
        load_config(write(tmp_path, MINIMAL + "    unknown_halt_s: 0\n"))


def test_restart_and_load_fail_defaults(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL))
    assert (cfg.load_fail_max_retries, cfg.load_fail_retry_wait_s) == (3, 10.0)
    assert (cfg.restart_free_count, cfg.restart_backoff_base_s) == (2, 60.0)
    assert (cfg.restart_backoff_max_s, cfg.recovery_give_up_s) == (900.0, 10800.0)


@pytest.mark.parametrize("key,bad", [
    ("load_fail_max_retries", "'3'"), ("load_fail_max_retries", "2.5"),
    ("load_fail_max_retries", "0"), ("load_fail_max_retries", "-1"),
    ("load_fail_retry_wait_s", "x"), ("load_fail_retry_wait_s", "0"),
    ("restart_free_count", "1.5"), ("restart_free_count", "-1"),
    ("restart_backoff_base_s", "abc"), ("restart_backoff_base_s", "0"),
    ("restart_backoff_max_s", "abc"), ("restart_backoff_max_s", "30"),  # < base (60)
    ("recovery_give_up_s", "abc"), ("recovery_give_up_s", "0"),
    ("recovery_give_up_s", "900"),  # must exceed restart_backoff_max_s
])
def test_restart_and_load_fail_keys_validated(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write(tmp_path, MINIMAL + f"    {key}: {bad}\n"))


def test_restart_free_count_may_be_zero_and_limits_accept_valid_values(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL + "    restart_free_count: 0\n"
                                                "    restart_backoff_base_s: 30\n"
                                                "    restart_backoff_max_s: 30\n"
                                                "    recovery_give_up_s: 60\n"))
    assert cfg.restart_free_count == 0 and cfg.restart_backoff_max_s == 30.0


def test_ld_tool_paths_follow_the_style_of_ldplayer_path(tmp_path):
    from bot.config import ld_tool
    assert ld_tool(r"D:\LDPlayer\LDPlayer9", "adb.exe") == r"D:\LDPlayer\LDPlayer9\adb.exe"
    # WSL: the bot runs in Linux and calls the Windows exes through /mnt/d (interop)
    assert ld_tool("/mnt/d/LDPlayer/LDPlayer9", "adb.exe") == "/mnt/d/LDPlayer/LDPlayer9/adb.exe"
    cfg = load_config(write(tmp_path, "ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'\nmode: level\n"))
    assert cfg.adb_path == "/mnt/d/LDPlayer/LDPlayer9/adb.exe"


def test_guide_unknown_grace_default_and_validation(tmp_path):
    assert load_config(write(tmp_path, MINIMAL)).guide_unknown_grace_s == 30.0
    with pytest.raises(ConfigError, match="guide_unknown_grace_s"):
        load_config(write(tmp_path, MINIMAL + "    guide_unknown_grace_s: 0\n"))


# ---- D52 task switches ----
def test_tasks_default_by_mode():
    from bot.config import TASKS, default_tasks
    # "arena" (unexplored game mode, rep. condition probe) is the one task that is never on unless a config names it
    assert {t for t, on in default_tasks("quest").items() if not on} == {"arena"}
    assert set(default_tasks("quest")) == set(TASKS)
    assert [t for t, on in default_tasks("level").items() if on] == ["bot_page"]
    assert not any(default_tasks("monster").values())


def test_tasks_override_and_validation(tmp_path):
    cfg = load_config(write(tmp_path, MINIMAL + "    tasks: {reputation: true}\n"))
    assert cfg.task_on("reputation") and not cfg.task_on("qi_upgrade")
    for bad in ("tasks: {nope: true}", "tasks: {reputation: 1}", "tasks: [reputation]"):
        with pytest.raises(ConfigError):
            load_config(write(tmp_path, MINIMAL + f"    {bad}\n"))
