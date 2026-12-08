"""configs/control.local.yaml: load, validate, render, and the duck-typed surface of the orchestrator."""
import pytest
import yaml

from bot.control.config import ControlConfig, InstanceSpec, load_control_config
from bot.fleet.errors import FleetConfigError, FleetError
from bot.fleet.orchestrator import FleetOrchestrator
from tests.test_fleet_common import BASE_BOT, FakeClock, FakePopen

PHRASE = "yes-instance-0-is-my-main-account"


def write(root, instances=None, bot_yaml=BASE_BOT, **over):
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "bot.yaml").write_text(bot_yaml, encoding="utf-8")
    d = {"machine_id": "pc1",
         "instances": instances if instances is not None else [
             {"index": 2, "label": "fresh2", "bot_config": "config/bot.yaml"}]}
    d.update(over)
    p = root / "control.yaml"
    p.write_text(yaml.safe_dump({k: v for k, v in d.items() if v is not None}), encoding="utf-8")
    return p


def load(root, **kw):
    return load_control_config(write(root, **kw), repo_root=root)


def spec(index, **over):
    d = {"index": index, "label": f"l{index}", "bot_config": "config/bot.yaml"}
    d.update(over)
    return d


def test_defaults(tmp_path):
    cfg = load(tmp_path)
    assert cfg.machine_id == "pc1" and cfg.port == 8765
    assert cfg.active == (2,)
    assert cfg.max_parallel == 2 and cfg.stagger_s == 60
    assert cfg.min_free_ram_mb == 800 and cfg.start_min_free_ram_mb == 1000
    assert cfg.preview_min_interval_s == 15
    s = cfg.specs[0]
    assert isinstance(s, InstanceSpec)
    assert (s.index, s.label) == (2, "fresh2")
    assert s.modes == ("quest", "level", "monster") and s.default_mode == "quest"


def test_instance_zero_needs_exact_phrase(tmp_path):
    with pytest.raises(FleetConfigError) as e:
        load(tmp_path, instances=[spec(0)])
    assert "main_account_opt_in" in str(e.value)
    for bad in ("yes", "YES-INSTANCE-0-IS-MY-MAIN-ACCOUNT", True, ""):
        with pytest.raises(FleetConfigError):
            load(tmp_path, instances=[spec(0)], main_account_opt_in=bad)
    cfg = load(tmp_path, instances=[spec(0)], main_account_opt_in=PHRASE)
    assert cfg.active == (0,) and cfg.main_opt_in is True
    assert cfg.check_allowed(0) == 0


def test_instance_zero_blocked_without_opt_in_at_check_allowed(tmp_path):
    cfg = load(tmp_path)
    with pytest.raises(FleetError):
        cfg.check_allowed(0)


def test_zero_and_one_together_refused(tmp_path):
    with pytest.raises(FleetConfigError):
        load(tmp_path, instances=[spec(0), spec(1)], main_account_opt_in=PHRASE)


def test_duplicate_and_bad_index(tmp_path):
    with pytest.raises(FleetConfigError):
        load(tmp_path, instances=[spec(2), spec(2, label="x")])
    for bad in (-1, True, "2", 1.5):
        with pytest.raises(FleetConfigError):
            load(tmp_path, instances=[spec(bad)])
    with pytest.raises(FleetConfigError):
        load(tmp_path, instances=[])


@pytest.mark.parametrize("label", ["", "a b", "x" * 21, "ไทย", "a/b", None])
def test_bad_label(tmp_path, label):
    with pytest.raises(FleetConfigError):
        load(tmp_path, instances=[spec(2, label=label)])


def test_label_ok(tmp_path):
    assert load(tmp_path, instances=[spec(2, label="Fresh-2_a")]).specs[0].label == "Fresh-2_a"


def test_source_yaml_index_mismatch(tmp_path):
    with pytest.raises(FleetConfigError) as e:
        load(tmp_path, bot_yaml=BASE_BOT + "ldplayer_index: 5\n")
    assert str(tmp_path) not in str(e.value)
    assert load(tmp_path, bot_yaml=BASE_BOT + "ldplayer_index: 2\n").active == (2,)


@pytest.mark.parametrize("modes", [["sell"], ["quest", "sell"], ["nope"], [], "quest"])
def test_bad_modes(tmp_path, modes):
    with pytest.raises(FleetConfigError):
        load(tmp_path, instances=[spec(2, modes=modes)])


def test_default_mode_must_be_in_modes(tmp_path):
    with pytest.raises(FleetConfigError):
        load(tmp_path, instances=[spec(2, modes=["quest"], default_mode="level")])
    cfg = load(tmp_path, instances=[spec(2, modes=["level", "quest"], default_mode="level")])
    assert cfg.specs[0].default_mode == "level"


@pytest.mark.parametrize("key,val", [("stagger_s", 10), ("preview_min_interval_s", 1),
                                     ("port", 0), ("port", 70000), ("max_parallel", 0),
                                     ("min_free_ram_mb", 0), ("machine_id", "a b"),
                                     ("start_min_free_ram_mb", 500), ("bogus", 1)])
def test_bad_scalars(tmp_path, key, val):
    with pytest.raises(FleetConfigError):
        load(tmp_path, **{key: val})


def test_missing_and_invalid_files_have_no_paths(tmp_path):
    with pytest.raises(FleetConfigError) as e:
        load_control_config(tmp_path / "nope.yaml", repo_root=tmp_path)
    assert str(tmp_path) not in str(e.value)
    p = write(tmp_path)
    (tmp_path / "config" / "bot.yaml").unlink()
    with pytest.raises(FleetConfigError) as e:
        load_control_config(p, repo_root=tmp_path)
    assert str(tmp_path) not in str(e.value)


def test_timing_keys_and_status_interval(tmp_path):
    cfg = load(tmp_path, stop_grace_s=20, hung_grace_s=5, boot_timeout_s=99, backoff_min_s=10,
               backoff_max_s=20, stagger_s=45, max_parallel=1)
    assert (cfg.stop_grace_s, cfg.hung_grace_s, cfg.boot_timeout_s) == (20, 5, 99)
    assert (cfg.backoff_min_s, cfg.backoff_max_s, cfg.stagger_s) == (10, 20, 45)
    assert cfg.status_interval(2) == 10.0
    assert cfg.resolve_max_parallel() == 1
    assert cfg.launch_prefix == ()
    assert cfg.halt_rate_per_h >= 1 and cfg.disconnect_storm_n >= 1


def test_render_overrides_mode_index_and_port(tmp_path):
    cfg = load(tmp_path)
    out = cfg.render(2, "level")
    raw = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert raw["mode"] == "level" and raw["ldplayer_index"] == 2 and raw["adb_port"] == 5559
    assert out == tmp_path / "runtime" / "fleet" / "2" / "bot.yaml"
    raw = yaml.safe_load(cfg.render(2).read_text(encoding="utf-8"))
    assert raw["mode"] == "quest"  # default_mode


def test_render_refuses_sell_bad_mode_and_unlisted(tmp_path):
    cfg = load(tmp_path)
    for m in ("sell", "nope"):
        with pytest.raises(FleetConfigError):
            cfg.render(2, m)
    with pytest.raises(FleetError):
        cfg.render(3)
    with pytest.raises(FleetError):
        cfg.stop_path(3)


def test_orchestrator_accepts_control_config(tmp_path):
    cfg = load(tmp_path, instances=[spec(2), spec(3)], stagger_s=30)
    clock = FakeClock()
    popen = FakePopen()
    o = FleetOrchestrator(cfg, popen=popen, clock=clock, sleep=clock.sleep, wall=clock.wall,
                          free_ram=lambda: 5000, alert=lambda k: None, python="py",
                          autostart=False)
    assert o.request_start(2, "level")
    o.tick()
    assert o.states()[2] == "running"
    assert popen.procs[0].argv[-1] == "runtime/fleet/2/stop"
    with pytest.raises(FleetError):
        o.request_start(0)
    assert isinstance(cfg, ControlConfig)


def test_committed_example_loads_and_has_no_personal_data():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    ex = root / "configs" / "control.example.yaml"
    cfg = load_control_config(ex, repo_root=root)
    assert cfg.active == (2,) and not cfg.main_opt_in
    text = ex.read_text(encoding="utf-8")
    assert "/mnt/" not in text and "C:\\" not in text and "Users" not in text
    for bat in ("Control-Panel.bat", "run-control.bat"):
        raw = (root / "launcher" / bat).read_bytes()
        assert all(b < 128 for b in raw), bat  # English text only in .bat files


def test_declared_class_reads_char_class_and_never_raises(tmp_path):
    cfg = load(tmp_path)
    assert cfg.declared_class(2) is None                     # BASE_BOT declares no class
    (tmp_path / "config" / "bot.yaml").write_text(BASE_BOT + "\nchar_class: healer\n", encoding="utf-8")
    assert cfg.declared_class(2) == "healer"
    (tmp_path / "config" / "bot.yaml").write_text(BASE_BOT + "\nchar_class: random\n", encoding="utf-8")
    assert cfg.declared_class(2) is None                     # "random" = not decided yet
    (tmp_path / "config" / "bot.yaml").write_text(":::not yaml", encoding="utf-8")
    assert cfg.declared_class(2) is None
