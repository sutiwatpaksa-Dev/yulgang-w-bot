"""Fleet config (configs/fleet.local.yaml): load + validate, and render the per-instance bot configs.

Safety (D35): `instances` is an explicit list of the LDPlayer indexes the fleet may touch. Index 0
is the user's main test account and is refused everywhere, even if somebody lists it. Nothing in
an error message names a path or a command line.
"""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from bot.config import ConfigError, ld_tool, load_config
from bot.fleet.errors import FleetConfigError, FleetError
from bot.fleet.profile import DEFAULT_PROFILE, PROFILE_KEYS, resolve_profile, validate_profile

MAX_COUNT = 60
ALLOWED_MEMORY_MB = (256, 512, 1024, 1536, 2048, 3072, 4096, 6144, 8192)
DEFAULT_MAX_PARALLEL = 2  # 'auto' without a calibration file
PROTECTED_INDEX = 0  # the user's main test account: never started, modified or stopped
FLEET_OWNED_BOT_KEYS = ("ldplayer_index", "adb_port", "ldplayer_path", "adb_path")

_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")
_MACHINE_RE = re.compile(r"[A-Za-z0-9_.-]{1,32}")
_TOP_KEYS = {"machine_id", "instances", "count", "template", "name_prefix", "cpu", "memory_mb",
             "resolution", "max_parallel", "stagger_s", "base_bot_config", "overrides", "abort",
             "launch_prefix", "run_s", "rest_s", "backoff_min_s", "backoff_max_s",
             "hung_grace_s", "boot_timeout_s", "stop_grace_s", "profiles", "profile_seed"}


def adb_port(index: int) -> int:
    """adb port of LDPlayer instance `index` (verified for 0 and 1: 5555 + 2 * index)."""
    return 5555 + 2 * index


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class FleetPaths:
    """Everything the fleet writes lives under <repo>/runtime/fleet (git-ignored)."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.fleet_dir = self.root / "runtime" / "fleet"
        self.fleet_status = self.fleet_dir / "fleet_status.json"
        self.calibration = self.fleet_dir / "calibration.json"
        self.fleet_stop = self.fleet_dir / "stop"
        self.lock = self.fleet_dir / "orchestrator.lock"
        self.alerts_log = self.fleet_dir / "alerts.log"

    def instance_dir(self, i: int) -> Path:
        return self.fleet_dir / str(i)

    def bot_yaml(self, i: int) -> Path:
        return self.instance_dir(i) / "bot.yaml"

    def stop_file(self, i: int) -> Path:
        return self.instance_dir(i) / "stop"

    def logs_dir(self, i: int) -> Path:
        return self.instance_dir(i) / "logs"

    def captures_dir(self, i: int) -> Path:
        return self.instance_dir(i) / "captures"

    def profile(self, i: int) -> Path:
        return self.instance_dir(i) / "profile.json"

    def status_file(self, i: int) -> Path:
        return self.logs_dir(i) / "status.json"

    # relative forms for the bot's command line (the bot resolves them against the repo root)
    def rel_bot_yaml(self, i: int) -> str:
        return f"runtime/fleet/{i}/bot.yaml"

    def rel_stop_file(self, i: int) -> str:
        return f"runtime/fleet/{i}/stop"

    def rel_logs_dir(self, i: int) -> str:
        return f"runtime/fleet/{i}/logs"

    def rel_captures_dir(self, i: int) -> str:
        return f"runtime/fleet/{i}/captures"


@dataclass(frozen=True)
class FleetConfig:
    machine_id: str
    instances: tuple
    count: int
    template: int
    name_prefix: str
    cpu: int
    memory_mb: int
    resolution: tuple
    max_parallel: Any  # "auto" or int
    stagger_s: float
    base_bot_config: str
    repo_root: Path
    ldplayer_path: str
    package: str
    min_free_ram_mb: int = 1500
    halt_rate_per_h: int = 6
    disconnect_storm_n: int = 5
    disconnect_storm_window_s: float = 300.0
    launch_prefix: tuple = ()
    run_s: float | None = None  # waves: accepted and validated, NOT acted on yet
    rest_s: float | None = None
    backoff_min_s: float = 60.0
    backoff_max_s: float = 900.0
    hung_grace_s: float = 30.0
    boot_timeout_s: float = 180.0
    stop_grace_s: float = 60.0
    overrides: dict = field(default_factory=dict)
    profile: dict = field(default_factory=lambda: dict(DEFAULT_PROFILE))  # profiles.default
    profile_overrides: dict = field(default_factory=dict)  # index -> profile keys
    profile_seed: int = 0
    intervals: dict = field(default_factory=dict)  # index -> notify_status_interval_s
    base_interval_s: float = 10.0

    # ---- derived -----------------------------------------------------------------------------
    @property
    def paths(self) -> FleetPaths:
        return FleetPaths(self.repo_root)

    @property
    def active(self) -> tuple:
        """The instances this run starts: the first `count` of the listed ones."""
        return self.instances[:self.count]

    @property
    def ldconsole_path(self) -> str:
        return ld_tool(self.ldplayer_path, "ldconsole.exe")

    @property
    def adb_path(self) -> str:
        return ld_tool(self.ldplayer_path, "adb.exe")

    def name_for(self, i: int) -> str:
        return f"{self.name_prefix}{i}"

    def status_interval(self, i: int) -> float:
        return float(self.intervals.get(i, self.base_interval_s))

    def is_allowed(self, i: Any) -> bool:
        return _is_int(i) and i != PROTECTED_INDEX and i in self.instances

    def check_allowed(self, i: Any) -> int:
        if not self.is_allowed(i):
            raise FleetError("not_allowed")
        return i

    def stop_path(self, i: int) -> Path:
        return self.paths.stop_file(self.check_allowed(i))

    # ---- max_parallel -------------------------------------------------------------------------
    def resolve_max_parallel(self) -> int:
        if _is_int(self.max_parallel):
            n = self.max_parallel
        else:
            n = DEFAULT_MAX_PARALLEL
            try:
                data = json.loads(self.paths.calibration.read_text(encoding="utf-8"))
                v = data.get("max_parallel") if isinstance(data, dict) else None
                if _is_int(v) and v >= 1:
                    n = v
            except (OSError, ValueError):
                pass
        return max(1, min(n, len(self.active)))

    # ---- render --------------------------------------------------------------------------------
    def _base_raw(self) -> dict:
        raw = yaml.safe_load(_resolve(self.repo_root, self.base_bot_config).read_text(
            encoding="utf-8"))
        return dict(raw)

    def merged_bot_config(self, i: int) -> dict:
        merged = self._base_raw()
        merged.update(self.overrides.get(i, {}))
        merged.update(resolve_profile(self, i))  # resolved once, stored in profile.json
        merged["ldplayer_index"] = i
        merged["adb_port"] = adb_port(i)
        return merged

    def render(self, i: int, mode: str | None = None, tasks: dict | None = None) -> Path:
        """Write runtime/fleet/<i>/bot.yaml (+ logs/ and captures/) and return its path.
        `mode` (control panel) overrides the mode of the merged config."""
        self.check_allowed(i)
        p = self.paths
        p.logs_dir(i).mkdir(parents=True, exist_ok=True)
        p.captures_dir(i).mkdir(parents=True, exist_ok=True)
        out = p.bot_yaml(i)
        merged = self.merged_bot_config(i)
        if mode is not None:
            merged["mode"] = mode
        if tasks is not None:
            merged["tasks"] = dict(tasks)
        out.write_text(yaml.safe_dump(merged, allow_unicode=True, sort_keys=False),
                       encoding="utf-8")
        return out


def _resolve(root: Path, p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else root / path


def _err(msg: str) -> FleetConfigError:
    return FleetConfigError(msg)


def _validate_bot_merge(merged: dict, label: str) -> Any:
    """Run the real bot validator over a merged config; returns the BotConfig."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bot.yaml"
        p.write_text(yaml.safe_dump(merged, allow_unicode=True, sort_keys=False),
                     encoding="utf-8")
        try:
            return load_config(p)
        except ConfigError as e:
            raise _err(f"{label}: {str(e).replace(str(p), '<config>')}") from None


def load_fleet_config(path: str | Path, repo_root: str | Path | None = None) -> FleetConfig:
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    p = Path(path)
    if not p.is_file():
        raise _err("fleet config file not found")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        raise _err("fleet config is not valid YAML") from None
    if not isinstance(raw, dict):
        raise _err("fleet config: top level must be a mapping of key: value")
    for key in raw:
        if key not in _TOP_KEYS:
            raise _err(f"unknown key: {key}")

    # identity
    mid = raw.get("machine_id")
    if not isinstance(mid, str) or not _MACHINE_RE.fullmatch(mid):
        raise _err("machine_id: required, 1..32 chars of letters, digits, _ . -")

    inst = raw.get("instances")
    if not isinstance(inst, list) or not inst:
        raise _err("instances: required, a non-empty list of instance indexes "
                   "(the instances the fleet may run; index 0 is never allowed)")
    if not all(_is_int(n) for n in inst):
        raise _err("instances: must be integers")
    if PROTECTED_INDEX in inst:
        raise _err("instances: index 0 is the main account and can never be part of the fleet")
    if any(n < 1 for n in inst):
        raise _err("instances: indexes must be >= 1")
    if len(set(inst)) != len(inst):
        raise _err("instances: duplicate index")
    if len(inst) > MAX_COUNT:
        raise _err(f"instances: at most {MAX_COUNT} entries")

    count = raw.get("count", len(inst))
    if not _is_int(count) or not 1 <= count <= MAX_COUNT:
        raise _err(f"count: must be an integer between 1 and {MAX_COUNT}")
    if count > len(inst):
        raise _err("count: larger than the number of listed instances")

    template = raw.get("template", 0)
    if not _is_int(template) or template < 0:
        raise _err("template: must be an instance index >= 0")

    prefix = raw.get("name_prefix", "yg")
    if not isinstance(prefix, str) or not _NAME_RE.fullmatch(prefix):
        raise _err("name_prefix: 1..20 chars of letters, digits, _ -")

    cpu = raw.get("cpu", 2)
    if not _is_int(cpu) or not 1 <= cpu <= 4:
        raise _err("cpu: must be an integer between 1 and 4")
    mem = raw.get("memory_mb", 2048)
    if not _is_int(mem) or mem not in ALLOWED_MEMORY_MB:
        raise _err(f"memory_mb: must be one of {ALLOWED_MEMORY_MB}")
    res = raw.get("resolution", [1600, 900, 240])
    if not (isinstance(res, list) and len(res) == 3 and all(_is_int(n) and n > 0 for n in res)):
        raise _err("resolution: expected [width, height, dpi] positive integers")

    mp = raw.get("max_parallel", "auto")
    if not (mp == "auto" and isinstance(mp, str) or (_is_int(mp) and mp >= 1)):
        raise _err("max_parallel: 'auto' or an integer >= 1")

    stagger = raw.get("stagger_s", 60)
    if not _is_num(stagger) or stagger < 30:
        raise _err("stagger_s: a number >= 30")

    base = raw.get("base_bot_config")
    if not isinstance(base, str) or not base:
        raise _err("base_bot_config: required (path of the bot config used as the template)")

    # abort
    abort = raw.get("abort", {})
    if not isinstance(abort, dict):
        raise _err("abort: expected a mapping")
    for k in abort:
        if k not in ("min_free_ram_mb", "halt_rate_per_h", "disconnect_storm"):
            raise _err(f"abort: unknown key {k}")
    min_ram = abort.get("min_free_ram_mb", 1500)
    if not _is_int(min_ram) or min_ram <= 0:
        raise _err("abort.min_free_ram_mb: an integer > 0")
    halt_rate = abort.get("halt_rate_per_h", 6)
    if not _is_int(halt_rate) or halt_rate < 1:
        raise _err("abort.halt_rate_per_h: an integer >= 1")
    storm = abort.get("disconnect_storm", {"n": 5, "window_s": 300})
    if not (isinstance(storm, dict) and set(storm) == {"n", "window_s"}):
        raise _err("abort.disconnect_storm: expected {n: .., window_s: ..}")
    if not _is_int(storm["n"]) or storm["n"] < 1:
        raise _err("abort.disconnect_storm.n: an integer >= 1")
    if not _is_num(storm["window_s"]) or storm["window_s"] <= 0:
        raise _err("abort.disconnect_storm.window_s: a number > 0")

    # launching
    prefix_cmd = raw.get("launch_prefix", [])
    if not (isinstance(prefix_cmd, list) and all(isinstance(a, str) and a for a in prefix_cmd)):
        raise _err("launch_prefix: expected a list of non-empty strings (default [] = direct)")

    run_s, rest_s = raw.get("run_s"), raw.get("rest_s")
    if (run_s is None) != (rest_s is None):
        raise _err("run_s / rest_s: set both or neither")
    if run_s is not None:
        if not _is_num(run_s) or run_s < 60:
            raise _err("run_s: a number >= 60")
        if not _is_num(rest_s) or rest_s < 0:
            raise _err("rest_s: a number >= 0")

    bmin = raw.get("backoff_min_s", 60)
    bmax = raw.get("backoff_max_s", 900)
    if not _is_num(bmin) or bmin <= 0:
        raise _err("backoff_min_s: a number > 0")
    if not _is_num(bmax) or bmax < bmin:
        raise _err("backoff_max_s: a number >= backoff_min_s")
    hung = raw.get("hung_grace_s", 30)
    if not _is_num(hung) or hung < 0:
        raise _err("hung_grace_s: a number >= 0")
    boot = raw.get("boot_timeout_s", 180)
    if not _is_num(boot) or boot <= 0:
        raise _err("boot_timeout_s: a number > 0")
    stopg = raw.get("stop_grace_s", 60)
    if not _is_num(stopg) or stopg <= 0:
        raise _err("stop_grace_s: a number > 0")

    # character profile (D37): only used when an account is created
    seed = raw.get("profile_seed", 0)
    if not _is_int(seed) or seed < 0:
        raise _err("profile_seed: an integer >= 0")
    profiles = raw.get("profiles", {})
    if not isinstance(profiles, dict) or set(profiles) - {"default"}:
        raise _err("profiles: expected a mapping with only the key 'default'")
    default_profile = dict(DEFAULT_PROFILE)
    default_profile.update(validate_profile(profiles.get("default", {}), "profiles.default"))

    # base bot config
    base_path = _resolve(root, base)
    if not base_path.is_file():
        raise _err("base_bot_config: file not found")
    try:
        base_raw = yaml.safe_load(base_path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        raise _err("base_bot_config: not valid YAML") from None
    if not isinstance(base_raw, dict):
        raise _err("base_bot_config: top level must be a mapping")
    base_cfg = _validate_bot_merge(dict(base_raw), "base_bot_config")

    # overrides
    overrides_raw = raw.get("overrides", {})
    if not isinstance(overrides_raw, dict):
        raise _err("overrides: expected a mapping of instance index -> bot keys")
    overrides: dict = {}
    profile_overrides: dict = {}
    intervals: dict = {}
    for idx, ov in overrides_raw.items():
        if not _is_int(idx):
            raise _err("overrides: keys must be instance indexes")
        if idx == PROTECTED_INDEX or idx not in inst:
            raise _err(f"overrides: instance {idx} is not in the fleet's instances list")
        if not isinstance(ov, dict):
            raise _err(f"overrides[{idx}]: expected a mapping of bot config keys")
        for k in ov:
            if k in FLEET_OWNED_BOT_KEYS:
                raise _err(f"overrides[{idx}]: {k} is set by the fleet")
        prof_part = validate_profile({k: v for k, v in ov.items() if k in PROFILE_KEYS},
                                     f"overrides[{idx}]")
        ov = {k: v for k, v in ov.items() if k not in PROFILE_KEYS}
        if prof_part:
            profile_overrides[idx] = prof_part
        merged = dict(base_raw)
        merged.update(ov)
        merged["ldplayer_index"] = idx
        merged["adb_port"] = adb_port(idx)
        bcfg = _validate_bot_merge(merged, f"overrides[{idx}]")
        overrides[idx] = dict(ov)
        intervals[idx] = bcfg.notify_status_interval_s

    return FleetConfig(
        machine_id=mid, instances=tuple(inst), count=count, template=template,
        name_prefix=prefix, cpu=cpu, memory_mb=mem, resolution=tuple(res), max_parallel=mp,
        stagger_s=float(stagger), base_bot_config=base, repo_root=root,
        ldplayer_path=base_cfg.ldplayer_path, package=base_cfg.package,
        min_free_ram_mb=min_ram, halt_rate_per_h=halt_rate, disconnect_storm_n=storm["n"],
        disconnect_storm_window_s=float(storm["window_s"]), launch_prefix=tuple(prefix_cmd),
        run_s=float(run_s) if run_s is not None else None,
        rest_s=float(rest_s) if rest_s is not None else None,
        backoff_min_s=float(bmin), backoff_max_s=float(bmax), hung_grace_s=float(hung),
        boot_timeout_s=float(boot), stop_grace_s=float(stopg), overrides=overrides,
        intervals=intervals, base_interval_s=base_cfg.notify_status_interval_s,
        profile=default_profile, profile_overrides=profile_overrides, profile_seed=seed)
