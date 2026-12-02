"""configs/fleet.local.yaml: loading, validation of every key, render() of per-instance bot.yaml."""
import json
import random
from pathlib import Path

import pytest
import yaml

from bot.config import load_config
from bot.fleet.errors import FleetConfigError, FleetError
from bot.fleet.instance_cfg import adb_port, load_fleet_config
from tests.test_fleet_common import fleet_dict, make_cfg, write_fleet

REPO = Path(__file__).resolve().parents[1]


def bad(tmp_path, **over):
    with pytest.raises(FleetConfigError):
        make_cfg(tmp_path, **over)


# ---- the shipped example -------------------------------------------------------------------

def test_example_loads_and_never_lists_index_zero():
    cfg = load_fleet_config(REPO / "configs" / "fleet.example.yaml", repo_root=REPO)
    assert 0 not in cfg.instances
    assert len(cfg.instances) >= 1
    raw = yaml.safe_load((REPO / "configs" / "fleet.example.yaml").read_text(encoding="utf-8"))
    assert 0 not in raw["instances"]


def test_runtime_is_gitignored():
    lines = [ln.strip() for ln in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()]
    assert "runtime/" in lines


# ---- valid ---------------------------------------------------------------------------------

def test_minimal_valid_with_defaults(tmp_path):
    p = tmp_path / "f.yaml"
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "b.yaml").write_text(
        "ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'\nmode: quest\n", encoding="utf-8")
    p.write_text(yaml.safe_dump({"machine_id": "m", "instances": [1, 2],
                                 "base_bot_config": "config/b.yaml"}), encoding="utf-8")
    cfg = load_fleet_config(p, repo_root=tmp_path)
    assert cfg.instances == (1, 2) and cfg.count == 2 and cfg.template == 0
    assert cfg.max_parallel == "auto" and cfg.stagger_s >= 30
    assert cfg.min_free_ram_mb == 1500
    assert cfg.resolution == (1600, 900, 240)
    assert cfg.active == (1, 2)


def test_count_selects_first_listed_instances(tmp_path):
    cfg = make_cfg(tmp_path, instances=[5, 3, 9], count=2)
    assert cfg.active == (5, 3) and cfg.instances == (5, 3, 9)


def test_status_interval_per_instance(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"notify_status_interval_s": 30}})
    assert cfg.status_interval(1) == 10.0
    assert cfg.status_interval(2) == 30.0


def test_missing_file_is_config_error(tmp_path):
    with pytest.raises(FleetConfigError):
        load_fleet_config(tmp_path / "nope.yaml", repo_root=tmp_path)


@pytest.mark.parametrize("text", ["", "- a\n- b\n", "just a string", "a: [unclosed"])
def test_non_mapping_or_bad_yaml(tmp_path, text):
    p = tmp_path / "f.yaml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(FleetConfigError):
        load_fleet_config(p, repo_root=tmp_path)


# ---- every key ------------------------------------------------------------------------------

def test_unknown_key(tmp_path):
    bad(tmp_path, bogus=1)


@pytest.mark.parametrize("val", [None, "", [], [0], [1, 1], [1, "2"], [-1], "1,2", [True],
                                 [1.5]])
def test_instances_invalid(tmp_path, val):
    if val is None:
        d = fleet_dict()
        del d["instances"]
        write_fleet(tmp_path)  # base config exists
        (tmp_path / "fleet.yaml").write_text(yaml.safe_dump(d), encoding="utf-8")
        with pytest.raises(FleetConfigError):
            load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)
    else:
        bad(tmp_path, instances=val, count=None)


def test_instances_containing_zero_is_refused_even_with_others(tmp_path):
    bad(tmp_path, instances=[0, 1, 2], count=None)


def test_instances_more_than_60(tmp_path):
    bad(tmp_path, instances=list(range(1, 62)), count=None)


@pytest.mark.parametrize("n", [0, -1, 61, 1.5, "3", True])
def test_count_invalid(tmp_path, n):
    bad(tmp_path, count=n)


def test_count_larger_than_instances(tmp_path):
    bad(tmp_path, instances=[1, 2], count=3)


@pytest.mark.parametrize("n", [1, 60])
def test_count_bounds_ok(tmp_path, n):
    cfg = make_cfg(tmp_path, instances=list(range(1, 61)), count=n)
    assert len(cfg.active) == n


@pytest.mark.parametrize("val", ["", "a b", "x" * 40, 5, "../x", "a;b", None])
def test_machine_id_invalid(tmp_path, val):
    d = fleet_dict(machine_id=val)
    if val is None:
        d.pop("machine_id", None)
    write_fleet(tmp_path)
    (tmp_path / "fleet.yaml").write_text(yaml.safe_dump(d), encoding="utf-8")
    with pytest.raises(FleetConfigError):
        load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)


@pytest.mark.parametrize("val", [-1, "0", 1.5, True])
def test_template_invalid(tmp_path, val):
    bad(tmp_path, template=val)


@pytest.mark.parametrize("val", ["", "a b", "x" * 30, "a;b", "ไทย", 5])
def test_name_prefix_invalid(tmp_path, val):
    bad(tmp_path, name_prefix=val)


@pytest.mark.parametrize("val", [0, 5, -1, 2.5, "2", True])
def test_cpu_invalid(tmp_path, val):
    bad(tmp_path, cpu=val)


@pytest.mark.parametrize("val", [1, 4])
def test_cpu_bounds(tmp_path, val):
    assert make_cfg(tmp_path, cpu=val).cpu == val


@pytest.mark.parametrize("val", [0, 100, 300, 9000, 2049, "2048", 2048.0, True])
def test_memory_invalid(tmp_path, val):
    bad(tmp_path, memory_mb=val)


@pytest.mark.parametrize("val", [256, 1024, 2048, 4096, 8192])
def test_memory_allowed(tmp_path, val):
    assert make_cfg(tmp_path, memory_mb=val).memory_mb == val


@pytest.mark.parametrize("val", [[1600, 900], [1600, 900, 0], [0, 900, 240], [1600, "900", 240],
                                 "1600,900,240", [1600, 900, 240, 1], [-1, 900, 240]])
def test_resolution_invalid(tmp_path, val):
    bad(tmp_path, resolution=val)


@pytest.mark.parametrize("val", [0, -1, "many", 1.5, True, "AUTO2"])
def test_max_parallel_invalid(tmp_path, val):
    bad(tmp_path, max_parallel=val)


@pytest.mark.parametrize("val", ["auto", 1, 3])
def test_max_parallel_valid(tmp_path, val):
    assert make_cfg(tmp_path, max_parallel=val).max_parallel == val


@pytest.mark.parametrize("val", [0, 29, 29.9, -5, "60", True])
def test_stagger_invalid(tmp_path, val):
    bad(tmp_path, stagger_s=val)


def test_stagger_30_ok(tmp_path):
    assert make_cfg(tmp_path, stagger_s=30).stagger_s == 30.0


def test_base_bot_config_missing(tmp_path):
    bad(tmp_path, base_bot_config="config/missing.yaml")


def test_base_bot_config_must_be_valid(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "base.yaml").write_text("mode: quest\n", encoding="utf-8")  # no path
    bad(tmp_path)


def test_base_bot_config_path_not_leaked_in_error(tmp_path):
    with pytest.raises(FleetConfigError) as e:
        make_cfg(tmp_path, base_bot_config="config/missing.yaml")
    assert str(tmp_path) not in str(e.value)


@pytest.mark.parametrize("abort", [
    {"min_free_ram_mb": 0}, {"min_free_ram_mb": -5}, {"min_free_ram_mb": "x"},
    {"halt_rate_per_h": 0}, {"halt_rate_per_h": -1}, {"halt_rate_per_h": 1.5},
    {"disconnect_storm": {"n": 0, "window_s": 60}}, {"disconnect_storm": {"n": 3, "window_s": 0}},
    {"disconnect_storm": {"n": 3}}, {"disconnect_storm": 5}, {"bogus": 1}, "x",
])
def test_abort_invalid(tmp_path, abort):
    bad(tmp_path, abort=abort)


def test_abort_defaults(tmp_path):
    cfg = make_cfg(tmp_path, abort={})
    assert cfg.min_free_ram_mb == 1500
    assert cfg.halt_rate_per_h >= 1 and cfg.disconnect_storm_n >= 1
    assert cfg.disconnect_storm_window_s > 0


def test_abort_values(tmp_path):
    cfg = make_cfg(tmp_path, abort=dict(min_free_ram_mb=900, halt_rate_per_h=2,
                                        disconnect_storm=dict(n=4, window_s=120)))
    assert (cfg.min_free_ram_mb, cfg.halt_rate_per_h) == (900, 2)
    assert (cfg.disconnect_storm_n, cfg.disconnect_storm_window_s) == (4, 120.0)


@pytest.mark.parametrize("val", ["wsl.exe", [1, 2], ["ok", 3], [""]])
def test_launch_prefix_invalid(tmp_path, val):
    bad(tmp_path, launch_prefix=val)


def test_launch_prefix_default_direct(tmp_path):
    assert make_cfg(tmp_path).launch_prefix == ()
    assert make_cfg(tmp_path, launch_prefix=["wsl.exe", "-d", "X"]).launch_prefix == (
        "wsl.exe", "-d", "X")


@pytest.mark.parametrize("kw", [dict(run_s=0, rest_s=10), dict(run_s=600), dict(rest_s=10),
                                dict(run_s=600, rest_s=-1), dict(run_s="x", rest_s=1)])
def test_waves_invalid(tmp_path, kw):
    bad(tmp_path, **kw)


def test_waves_default_off_and_accepted(tmp_path):
    assert make_cfg(tmp_path).run_s is None
    cfg = make_cfg(tmp_path, run_s=3600, rest_s=600)
    assert (cfg.run_s, cfg.rest_s) == (3600.0, 600.0)


@pytest.mark.parametrize("kw", [dict(backoff_min_s=0), dict(backoff_min_s=100, backoff_max_s=50),
                                dict(hung_grace_s=-1), dict(boot_timeout_s=0)])
def test_timing_keys_invalid(tmp_path, kw):
    bad(tmp_path, **kw)


def test_backoff_defaults(tmp_path):
    cfg = make_cfg(tmp_path)
    assert (cfg.backoff_min_s, cfg.backoff_max_s) == (60.0, 900.0)


# ---- overrides ------------------------------------------------------------------------------

@pytest.mark.parametrize("ov", [
    {9: {"revive_mode": "revive_spawn"}},           # index not listed
    {0: {"revive_mode": "revive_spawn"}},           # index 0
    {1: {"revive_mode": "nope"}},                   # invalid value (validated by bot config)
    {1: {"no_such_key": 1}},                        # unknown bot key
    {1: {"ldplayer_index": 4}},                     # owned by the fleet
    {1: {"adb_port": 5560}},                        # owned by the fleet
    {1: {"ldplayer_path": "/x"}},                   # owned by the base config
    {1: "revive_spawn"},                            # not a mapping
    {"a": {"mode": "quest"}},                       # key is not an index
    "x",
])
def test_overrides_invalid(tmp_path, ov):
    bad(tmp_path, overrides=ov)


def test_overrides_valid(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"revive_mode": "revive_in_place", "mode": "quest"}})
    assert cfg.overrides[2]["revive_mode"] == "revive_in_place"


# ---- render ---------------------------------------------------------------------------------

def test_render_writes_instance_files(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"revive_mode": "revive_in_place"}})
    for i in cfg.instances:
        path = cfg.render(i)
        assert path == tmp_path / "runtime" / "fleet" / str(i) / "bot.yaml"
        loaded = load_config(path)
        assert loaded.ldplayer_index == i
        assert loaded.adb_port == adb_port(i) == 5555 + 2 * i
        assert loaded.serial == f"127.0.0.1:{5555 + 2 * i}"
        assert (path.parent / "logs").is_dir() and (path.parent / "captures").is_dir()
    assert load_config(cfg.paths.bot_yaml(2)).revive_mode == "revive_in_place"
    assert load_config(cfg.paths.bot_yaml(1)).revive_mode == "revive_spawn"


def test_render_overrides_cannot_change_port_or_index(tmp_path):
    cfg = make_cfg(tmp_path)
    base = tmp_path / "config" / "base.yaml"
    base.write_text(base.read_text() + "adb_port: 9999\nldplayer_index: 7\n", encoding="utf-8")
    loaded = load_config(cfg.render(3))
    assert (loaded.adb_port, loaded.ldplayer_index) == (5561, 3)


def test_render_refuses_zero_and_unlisted_property(tmp_path):
    cfg = make_cfg(tmp_path)
    rng = random.Random(7)
    tried = [0, -1, 5, 99]
    tried += [rng.randint(-20, 300) for _ in range(200)]
    for i in tried:
        if i in cfg.instances:
            continue
        with pytest.raises(FleetError) as e:
            cfg.render(i)
        assert e.value.kind == "not_allowed"
        assert not (tmp_path / "runtime" / "fleet" / str(i)).exists()


def test_paths_stop_file_location(tmp_path):
    cfg = make_cfg(tmp_path)
    assert cfg.paths.stop_file(2) == tmp_path / "runtime" / "fleet" / "2" / "stop"
    assert cfg.paths.rel_stop_file(2) == "runtime/fleet/2/stop"
    assert cfg.paths.rel_bot_yaml(2) == "runtime/fleet/2/bot.yaml"


def test_paths_refuse_unlisted_via_cfg_helpers(tmp_path):
    cfg = make_cfg(tmp_path)
    with pytest.raises(FleetError):
        cfg.stop_path(0)
    assert cfg.stop_path(1) == cfg.paths.stop_file(1)


# ---- max_parallel resolution -------------------------------------------------------------------

def test_max_parallel_int_is_used(tmp_path):
    assert make_cfg(tmp_path, max_parallel=3).resolve_max_parallel() == 3


def test_max_parallel_auto_defaults_to_two(tmp_path):
    assert make_cfg(tmp_path, max_parallel="auto").resolve_max_parallel() == 2


def test_max_parallel_auto_uses_calibration(tmp_path):
    cfg = make_cfg(tmp_path, max_parallel="auto")
    cfg.paths.fleet_dir.mkdir(parents=True)
    cfg.paths.calibration.write_text(json.dumps({"max_parallel": 3}), encoding="utf-8")
    assert cfg.resolve_max_parallel() == 3


@pytest.mark.parametrize("content", ["not json", "[]", '{"max_parallel": 0}',
                                     '{"max_parallel": "x"}', '{"max_parallel": -2}', "{}"])
def test_max_parallel_auto_ignores_bad_calibration(tmp_path, content):
    cfg = make_cfg(tmp_path, max_parallel="auto")
    cfg.paths.fleet_dir.mkdir(parents=True)
    cfg.paths.calibration.write_text(content, encoding="utf-8")
    assert cfg.resolve_max_parallel() == 2


def test_max_parallel_never_exceeds_active_count(tmp_path):
    assert make_cfg(tmp_path, instances=[1], count=1, max_parallel=5).resolve_max_parallel() == 1
