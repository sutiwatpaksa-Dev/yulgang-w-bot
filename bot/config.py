"""Bot configuration: load + validate a YAML file into a typed dataclass.

All tunable values live here / in the YAML file, never hard-coded elsewhere (Q3).
No account names, passwords or tokens belong in this file.
"""
from __future__ import annotations

import ntpath
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import yaml

MODES = ("monster", "level", "quest")
REVIVE_MODES = ("revive_spawn", "revive_in_place", "revive_in_place_free")


class ConfigError(ValueError):
    """Raised for any problem with the config file; message names the key."""


@dataclass(frozen=True)
class BotConfig:
    ldplayer_path: str
    mode: str = "monster"
    farm_monster: str | None = None
    adb_path: str = ""  # derived from ldplayer_path when empty
    adb_port: int = 5555
    ldplayer_index: int = 0  # instance index for ldconsole
    adb_timeout_s: float = 15.0  # per adb command
    boot_timeout_s: float = 120.0  # wait for emulator after reboot
    package: str = "com.efun.aerxjhw.sea.ld"
    activity: str = "com.efun.lqs.android.MainActivity"
    revive_mode: str = "revive_spawn"  # D10 default
    poll_interval_s: float = 1.5
    stall_seconds: float = 120.0
    death_window_s: float = 600.0
    max_deaths_in_window: int = 3
    hp_low_ratio: float = 0.3
    reference_resolution: tuple[int, int] = (1600, 900)

    @property
    def serial(self) -> str:
        return f"127.0.0.1:{self.adb_port}"


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_type(key: str, value: Any, expected: type) -> None:
    if expected is float:
        ok = _is_number(value)
    elif expected is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    else:
        ok = isinstance(value, expected)
    if not ok:
        raise ConfigError(f"{key}: expected {expected.__name__}, got {value!r}")


def load_config(path: str | Path) -> BotConfig:
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"config file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML in {p}: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError(f"{p}: top level must be a mapping of key: value")

    known = {f.name for f in fields(BotConfig)}
    for key in raw:
        if key not in known:
            raise ConfigError(f"unknown key: {key}")

    if "ldplayer_path" not in raw:
        raise ConfigError("missing required key: ldplayer_path")

    values = dict(raw)
    str_keys = ("ldplayer_path", "mode", "adb_path", "package", "activity", "revive_mode")
    for key in str_keys:
        if key in values:
            _check_type(key, values[key], str)
    if values.get("farm_monster") is not None:
        _check_type("farm_monster", values["farm_monster"], str)
    for key in ("adb_port", "max_deaths_in_window", "ldplayer_index"):
        if key in values:
            _check_type(key, values[key], int)
    for key in ("poll_interval_s", "stall_seconds", "death_window_s", "hp_low_ratio",
                "adb_timeout_s", "boot_timeout_s"):
        if key in values:
            _check_type(key, values[key], float)
            values[key] = float(values[key])

    if "reference_resolution" in values:
        res = values["reference_resolution"]
        if not (isinstance(res, (list, tuple)) and len(res) == 2
                and all(isinstance(n, int) and n > 0 for n in res)):
            raise ConfigError("reference_resolution: expected [width, height] positive ints")
        values["reference_resolution"] = (res[0], res[1])

    cfg = BotConfig(**values)

    if cfg.mode not in MODES:
        raise ConfigError(f"mode: must be one of {MODES}, got {cfg.mode!r}")
    if cfg.revive_mode not in REVIVE_MODES:
        raise ConfigError(f"revive_mode: must be one of {REVIVE_MODES}, got {cfg.revive_mode!r}")
    if cfg.mode == "monster" and not cfg.farm_monster:
        raise ConfigError("farm_monster: required when mode is 'monster'")
    for key in ("adb_port", "poll_interval_s", "stall_seconds", "death_window_s",
                "max_deaths_in_window", "adb_timeout_s", "boot_timeout_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    if cfg.ldplayer_index < 0:
        raise ConfigError("ldplayer_index: must be >= 0")
    if not 0 < cfg.hp_low_ratio < 1:
        raise ConfigError("hp_low_ratio: must be between 0 and 1 (exclusive)")

    if not cfg.adb_path:
        # LDPlayer path is a Windows path; build it Windows-style on any host.
        object.__setattr__(cfg, "adb_path", ntpath.join(cfg.ldplayer_path, "adb.exe"))
    return cfg
