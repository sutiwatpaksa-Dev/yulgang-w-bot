"""D37: per-instance character profile (class / gender / name / faction), chosen only when an
instance is created. `random` is resolved ONCE with a seeded RNG and stored in profile.json."""
import json

import pytest
import yaml

from bot.config import CHAR_CLASSES, CHAR_GENDERS, FACTIONS, ConfigError, load_config
from bot.fleet.cli import main
from bot.fleet.errors import FleetConfigError, FleetError
from bot.fleet.instance_cfg import FleetConfig, load_fleet_config
from bot.fleet.profile import resolve_profile
from tests.test_fleet_common import FakeManager, make_cfg, write_fleet

ARCHER_F = {"profiles": {"default": {"char_class": "archer", "char_gender": "female",
                                     "char_name": "random", "faction": "none"}}}


def bad(tmp_path, **over):
    with pytest.raises(FleetConfigError):
        make_cfg(tmp_path, **over)


def profile_json(cfg, i):
    return json.loads(cfg.paths.profile(i).read_text(encoding="utf-8"))


# ---- allowed sets ---------------------------------------------------------------------------

def test_allowed_sets():
    assert set(CHAR_CLASSES) == {"sword", "ninja", "spear", "harp", "saber", "healer", "archer"}
    assert set(CHAR_GENDERS) == {"male", "female"}
    assert set(FACTIONS) == {"none", "good", "evil", "fate"}


# ---- BotConfig accepts the four optional keys -----------------------------------------------------

def _bot(tmp_path, extra=""):
    p = tmp_path / "b.yaml"
    p.write_text("ldplayer_path: '/mnt/d/LD'\nmode: quest\n" + extra, encoding="utf-8")
    return load_config(p)


def test_botconfig_defaults(tmp_path):
    c = _bot(tmp_path)
    assert (c.char_class, c.char_gender, c.char_name, c.faction) == (None, None, "random", "none")


def test_botconfig_accepts_profile_keys(tmp_path):
    c = _bot(tmp_path, "char_class: archer\nchar_gender: female\nchar_name: random\nfaction: good\n")
    assert (c.char_class, c.char_gender, c.faction) == ("archer", "female", "good")


@pytest.mark.parametrize("line", ["char_class: wizard", "char_class: random", "char_gender: x",
                                  "char_gender: random", "faction: random", "faction: dark",
                                  "char_name: ''", "char_name: 5", "char_class: 3"])
def test_botconfig_rejects_bad_profile_values(tmp_path, line):
    with pytest.raises(ConfigError):
        _bot(tmp_path, line + "\n")


# ---- fleet config validation ------------------------------------------------------------------------

def test_default_profile_when_not_configured(tmp_path):
    cfg = make_cfg(tmp_path)
    assert cfg.profile == {"char_class": "random", "char_gender": "random",
                           "char_name": "random", "faction": "none"}


def test_profile_from_config(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    assert cfg.profile["char_class"] == "archer" and cfg.profile["char_gender"] == "female"


@pytest.mark.parametrize("prof", [
    {"char_class": "wizard"}, {"char_class": 3}, {"char_gender": "x"}, {"char_gender": None},
    {"faction": "dark"}, {"faction": "random"}, {"faction": 1}, {"char_name": ""}, {"char_name": 7},
    {"char_name": "x" * 40}, {"char_name": "a\nb"}, {"bogus": 1}, "archer",
])
def test_profile_invalid(tmp_path, prof):
    bad(tmp_path, profiles={"default": prof})


@pytest.mark.parametrize("profiles", [{"other": {}}, {"default": {}, "other": {}}, "x", []])
def test_profiles_structure_invalid(tmp_path, profiles):
    bad(tmp_path, profiles=profiles)


@pytest.mark.parametrize("cls", list(CHAR_CLASSES) + ["random"])
def test_all_classes_accepted(tmp_path, cls):
    assert make_cfg(tmp_path, profiles={"default": {"char_class": cls}}).profile[
        "char_class"] == cls


@pytest.mark.parametrize("fac", list(FACTIONS))
def test_all_factions_accepted(tmp_path, fac):
    assert make_cfg(tmp_path, profiles={"default": {"faction": fac}}).profile["faction"] == fac


def test_profile_seed_validation(tmp_path):
    for v in (-1, "x", 1.5, True):
        bad(tmp_path, profile_seed=v)
    assert make_cfg(tmp_path, profile_seed=7).profile_seed == 7


def test_override_profile_keys_are_validated_and_split(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"char_class": "ninja", "revive_mode": "revive_in_place"}})
    assert cfg.profile_overrides[2] == {"char_class": "ninja"}
    assert cfg.overrides[2] == {"revive_mode": "revive_in_place"}


@pytest.mark.parametrize("ov", [{1: {"char_class": "wizard"}}, {1: {"faction": "dark"}}, {1: {"faction": "random"}},
                                {9: {"char_class": "ninja"}}, {0: {"char_class": "ninja"}}])
def test_override_profile_invalid(tmp_path, ov):
    bad(tmp_path, overrides=ov)


def test_example_config_documents_profiles():
    from pathlib import Path
    raw = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs" /
                          "fleet.example.yaml").read_text(encoding="utf-8"))
    assert raw["profiles"]["default"]["char_class"] in CHAR_CLASSES + ("random",)
    assert raw["profiles"]["default"]["faction"] == "none"


# ---- resolution ------------------------------------------------------------------------------------------

def test_explicit_values_are_not_randomised(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    for i in cfg.instances:
        p = resolve_profile(cfg, i)
        assert p["char_class"] == "archer" and p["char_gender"] == "female"
        assert p["faction"] == "none" and p["char_name"] == "random"


def test_random_resolves_to_allowed_values(tmp_path):
    cfg = make_cfg(tmp_path, instances=list(range(1, 41)), count=40)
    seen_c, seen_g = set(), set()
    for i in cfg.instances:
        p = resolve_profile(cfg, i)
        seen_c.add(p["char_class"])
        seen_g.add(p["char_gender"])
        assert p["char_name"] == "random"
        assert p["faction"] == "none"  # faction is the user's own choice: never randomised
    assert seen_c <= set(CHAR_CLASSES) and len(seen_c) > 1
    assert seen_g == set(CHAR_GENDERS)


def test_seeded_resolution_is_deterministic(tmp_path):
    a = make_cfg(tmp_path / "a", instances=list(range(1, 21)), count=20, profile_seed=5)
    b = make_cfg(tmp_path / "b", instances=list(range(1, 21)), count=20, profile_seed=5)
    assert [resolve_profile(a, i) for i in a.instances] == [resolve_profile(b, i)
                                                             for i in b.instances]


def test_different_seed_changes_the_draw(tmp_path):
    a = make_cfg(tmp_path / "a", instances=list(range(1, 21)), count=20, profile_seed=1)
    b = make_cfg(tmp_path / "b", instances=list(range(1, 21)), count=20, profile_seed=2)
    assert [resolve_profile(a, i) for i in a.instances] != [resolve_profile(b, i)
                                                             for i in b.instances]


def test_stored_once_never_rerolled(tmp_path):
    cfg = make_cfg(tmp_path, instances=list(range(1, 21)), count=20, profile_seed=1)
    first = {i: resolve_profile(cfg, i) for i in cfg.instances}
    assert profile_json(cfg, 3) == first[3]
    raw = cfg.paths.profile(3).read_text(encoding="utf-8")
    # change the seed AND the declared profile: the stored choice must win
    write_fleet(tmp_path, instances=list(range(1, 21)), count=20, profile_seed=99,
                profiles={"default": {"char_class": "healer", "char_gender": "male"}})
    cfg2 = load_fleet_config(tmp_path / "fleet.yaml", repo_root=tmp_path)
    assert {i: resolve_profile(cfg2, i) for i in cfg2.instances} == first
    assert cfg2.paths.profile(3).read_text(encoding="utf-8") == raw


def test_profile_json_content_is_only_the_four_keys(tmp_path):
    cfg = make_cfg(tmp_path)
    resolve_profile(cfg, 1)
    data = profile_json(cfg, 1)
    assert set(data) == {"char_class", "char_gender", "char_name", "faction"}
    assert str(tmp_path) not in cfg.paths.profile(1).read_text(encoding="utf-8")


def test_override_beats_default(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"char_class": "ninja", "char_gender": "male"}},
                   **ARCHER_F)
    assert resolve_profile(cfg, 1)["char_class"] == "archer"
    p2 = resolve_profile(cfg, 2)
    assert (p2["char_class"], p2["char_gender"]) == ("ninja", "male")


def test_cli_values_beat_override_and_default(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"char_class": "ninja"}}, **ARCHER_F)
    p = resolve_profile(cfg, 2, {"char_class": "harp"})
    assert p["char_class"] == "harp" and p["char_gender"] == "female"


def test_cli_random_is_resolved_too(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    p = resolve_profile(cfg, 1, {"char_class": "random", "char_gender": "random"})
    assert p["char_class"] in CHAR_CLASSES and p["char_gender"] in CHAR_GENDERS


def test_stored_profile_conflicting_with_cli_is_refused(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    resolve_profile(cfg, 1)
    with pytest.raises(FleetError) as e:
        resolve_profile(cfg, 1, {"char_class": "ninja"})
    assert e.value.kind == "profile_locked"
    assert profile_json(cfg, 1)["char_class"] == "archer"
    assert resolve_profile(cfg, 1, {"char_class": "archer"})["char_class"] == "archer"


def test_corrupt_stored_profile_is_an_error_not_a_reroll(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.paths.instance_dir(1).mkdir(parents=True)
    cfg.paths.profile(1).write_text("{nope")
    with pytest.raises(FleetError) as e:
        resolve_profile(cfg, 1)
    assert e.value.kind == "profile_invalid"
    cfg.paths.profile(1).write_text(json.dumps({"char_class": "random", "char_gender": "male",
                                                "char_name": "random", "faction": "none"}))
    with pytest.raises(FleetError):
        resolve_profile(cfg, 1)  # an unresolved 'random' in the store is not valid


@pytest.mark.parametrize("i", [0, 5, 99, -1])
def test_resolve_refuses_index_zero_and_unlisted(tmp_path, i):
    cfg = make_cfg(tmp_path)
    with pytest.raises(FleetError) as e:
        resolve_profile(cfg, i)
    assert e.value.kind == "not_allowed"
    assert not (tmp_path / "runtime" / "fleet" / str(i)).exists()


# ---- render ------------------------------------------------------------------------------------------------------

def test_render_writes_resolved_profile_into_bot_yaml(tmp_path):
    cfg = make_cfg(tmp_path, overrides={2: {"char_class": "ninja"}}, **ARCHER_F)
    p1 = load_config(cfg.render(1))
    assert (p1.char_class, p1.char_gender, p1.char_name, p1.faction) == (
        "archer", "female", "random", "none")
    assert load_config(cfg.render(2)).char_class == "ninja"


def test_render_resolves_random_once_and_is_stable(tmp_path):
    cfg = make_cfg(tmp_path, instances=list(range(1, 21)), count=20)
    first = {i: yaml.safe_load(cfg.render(i).read_text(encoding="utf-8")) for i in cfg.instances}
    for i, data in first.items():
        assert data["char_class"] in CHAR_CLASSES and data["char_gender"] in CHAR_GENDERS
    again = {i: yaml.safe_load(cfg.render(i).read_text(encoding="utf-8")) for i in cfg.instances}
    assert first == again


def test_profile_overrides_in_base_config_are_replaced(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    base = tmp_path / "config" / "base.yaml"
    base.write_text(base.read_text() + "char_class: sword\n", encoding="utf-8")
    assert load_config(cfg.render(1)).char_class == "archer"


# ---- CLI: asked only at `create` ----------------------------------------------------------------------------------

def run(tmp_path, argv, manager=None):
    cfgp = tmp_path / "fleet.yaml"
    if not cfgp.exists():
        write_fleet(tmp_path, **ARCHER_F)
    return main(["--config", str(cfgp), *argv], manager_factory=lambda c: manager,
                repo_root=tmp_path)


def test_create_flags_choose_the_profile(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    assert run(tmp_path, ["create", "1", "--class", "ninja", "--gender", "male", "--faction",
                          "evil"], FakeManager()) == 0
    p = profile_json(cfg, 1)
    assert (p["char_class"], p["char_gender"], p["faction"]) == ("ninja", "male", "evil")
    assert load_config(cfg.paths.bot_yaml(1)).char_class == "ninja"


def test_create_random_flags(tmp_path):
    cfg = make_cfg(tmp_path)
    assert run(tmp_path, ["create", "1", "--class", "random", "--gender", "random"],
               FakeManager()) == 0
    p = profile_json(cfg, 1)
    assert p["char_class"] in CHAR_CLASSES and p["char_gender"] in CHAR_GENDERS


def test_create_without_flags_uses_the_configured_profile(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    assert run(tmp_path, ["create", "1"], FakeManager()) == 0
    assert profile_json(cfg, 1)["char_class"] == "archer"


@pytest.mark.parametrize("flags", [["--class", "wizard"], ["--gender", "x"], ["--faction", "dark"], ["--faction", "random"],
                                   ["--name", ""]])
def test_create_invalid_flags_clone_nothing(tmp_path, flags):
    mgr = FakeManager()
    assert run(tmp_path, ["create", "1", *flags], mgr) == 1
    assert not [c for c in mgr.calls if c[0] == "copy"]


def test_create_again_with_other_flags_is_refused(tmp_path):
    mgr = FakeManager()
    assert run(tmp_path, ["create", "1", "--class", "ninja"], mgr) == 0
    assert run(tmp_path, ["create", "1", "--class", "harp"], mgr) == 1
    assert run(tmp_path, ["create", "1", "--class", "ninja"], mgr) == 0


def test_run_command_does_not_accept_profile_flags(tmp_path):
    write_fleet(tmp_path, **ARCHER_F)
    assert run(tmp_path, ["run", "--class", "ninja"], FakeManager()) == 1


def test_refused_index_does_not_store_a_profile(tmp_path):
    cfg = make_cfg(tmp_path, **ARCHER_F)
    assert run(tmp_path, ["create", "0", "--class", "ninja"], FakeManager()) == 1
    assert not (tmp_path / "runtime" / "fleet" / "0").exists()
    assert not cfg.paths.profile(1).exists()
