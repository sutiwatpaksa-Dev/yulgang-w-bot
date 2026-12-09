"""Control panel config (configs/control.local.yaml): load + validate, and render per-instance bot configs.

Safety (D39): `instances` is the explicit list of LDPlayer indexes the panel may touch. Instance 0 (the
main account) is allowed ONLY with the exact opt-in phrase; 0 and 1 (a clone of the same account) can
never be listed together. Error messages never contain a path.

ControlConfig is duck-typed against FleetOrchestrator: it offers the same attributes FleetConfig does.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from bot.config import MODES, ld_tool
from bot.fleet.errors import FleetConfigError, FleetError
from bot.fleet.instance_cfg import FleetPaths, _validate_bot_merge, adb_port

OPT_IN_PHRASE = "yes-instance-0-is-my-main-account"
MAIN_INDEX = 0
PILOT_INDEX = 1  # a clone of the main account: never together with 0
DEFAULT_PORT = 8765
MAX_INSTANCES = 60

_LABEL_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")
_MACHINE_RE = re.compile(r"[A-Za-z0-9_.-]{1,32}")
_TOP_KEYS = {"machine_id", "port", "instances", "main_account_opt_in", "max_parallel", "stagger_s",
             "min_free_ram_mb", "start_min_free_ram_mb", "preview_min_interval_s", "backoff_min_s",
             "backoff_max_s", "hung_grace_s", "boot_timeout_s", "stop_grace_s", "halt_rate_per_h",
             "disconnect_storm", "launch_prefix"}
_SPEC_KEYS = {"index", "label", "bot_config", "modes", "default_mode", "adb_serial"}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _err(msg: str) -> FleetConfigError:
    return FleetConfigError(msg)


def _resolve(root: Path, p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else root / path


@dataclass(frozen=True)
class InstanceSpec:
    index: int
    label: str
    bot_config: str
    modes: tuple = ("quest", "level", "monster")
    default_mode: str = "quest"
    adb_serial: str = ""   # a physical device / box phone; empty = an LDPlayer instance


@dataclass(frozen=True)
class ControlConfig:
    machine_id: str
    port: int
    specs: tuple
    main_opt_in: bool
    max_parallel: int
    stagger_s: float
    min_free_ram_mb: int
    start_min_free_ram_mb: int
    preview_min_interval_s: float
    repo_root: Path
    ldplayer_path: str
    intervals: dict = field(default_factory=dict)  # index -> notify_status_interval_s
    halt_rate_per_h: int = 6
    disconnect_storm_n: int = 5
    disconnect_storm_window_s: float = 300.0
    launch_prefix: tuple = ()
    backoff_min_s: float = 60.0
    backoff_max_s: float = 900.0
    hung_grace_s: float = 30.0
    boot_timeout_s: float = 180.0
    stop_grace_s: float = 60.0
    source_path: str = ""  # the control yaml this config was loaded from (the panel's add-screen writes it)
    adb_exe: str = ""   # adb taken from the bot configs (needed when no LDPlayer is configured)

    # ---- derived -----------------------------------------------------------------------------
    @property
    def paths(self) -> FleetPaths:
        return FleetPaths(self.repo_root)

    @property
    def active(self) -> tuple:
        return tuple(s.index for s in self.specs)

    @property
    def ldconsole_path(self) -> str:
        return ld_tool(self.ldplayer_path, "ldconsole.exe")

    @property
    def adb_path(self) -> str:
        return self.adb_exe or ld_tool(self.ldplayer_path, "adb.exe")

    def serial(self, i: int) -> str:
        """adb serial of instance i: the device's own, or the LDPlayer instance's local port."""
        return self.spec(self.check_allowed(i)).adb_serial or f"127.0.0.1:{adb_port(i)}"

    def spec(self, i: int) -> InstanceSpec:
        for s in self.specs:
            if s.index == i:
                return s
        raise FleetError("not_allowed")

    def is_allowed(self, i: Any) -> bool:
        if not _is_int(i) or i not in self.active:
            return False
        return i != MAIN_INDEX or self.main_opt_in

    def check_allowed(self, i: Any) -> int:
        if not self.is_allowed(i):
            raise FleetError("not_allowed")
        return i

    def stop_path(self, i: int) -> Path:
        return self.paths.stop_file(self.check_allowed(i))

    def status_interval(self, i: int) -> float:
        return float(self.intervals.get(i, 10.0))

    def resolve_max_parallel(self) -> int:
        return max(1, min(self.max_parallel, len(self.active)))

    # ---- render --------------------------------------------------------------------------------
    def declared_class(self, i: int) -> str | None:
        """D58: the character class the instance's bot config declares (`char_class`), else None.
        Never raises: a missing/odd file just means "unknown" for the panel."""
        try:
            raw = _load_raw(_resolve(self.repo_root, self.spec(i).bot_config), "bot_config")
        except Exception:
            return None
        v = raw.get("char_class")
        return v if isinstance(v, str) and v and v != "random" else None

    def render(self, i: int, mode: str | None = None, tasks: dict | None = None) -> Path:
        """Write runtime/fleet/<i>/bot.yaml from the instance's source bot config and return it."""
        self.check_allowed(i)
        spec = self.spec(i)
        mode = mode if mode is not None else spec.default_mode
        if not isinstance(mode, str) or mode not in spec.modes:
            raise _err("mode: not allowed for this instance")
        raw = _load_raw(_resolve(self.repo_root, spec.bot_config), "bot_config")
        raw["mode"] = mode
        if tasks is not None:
            raw["tasks"] = dict(tasks)  # validated with the rest by _validate_bot_merge
        raw["ldplayer_index"] = i
        if spec.adb_serial:
            raw["adb_serial"] = spec.adb_serial     # a physical device: no local emulator port
        else:
            raw["adb_port"] = adb_port(i)
        _validate_bot_merge(raw, "bot_config")
        p = self.paths
        p.logs_dir(i).mkdir(parents=True, exist_ok=True)
        p.captures_dir(i).mkdir(parents=True, exist_ok=True)
        out = p.bot_yaml(i)
        out.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return out


def _load_raw(path: Path, label: str) -> dict:
    if not path.is_file():
        raise _err(f"{label}: file not found")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        raise _err(f"{label}: not valid YAML") from None
    if not isinstance(raw, dict):
        raise _err(f"{label}: top level must be a mapping")
    return dict(raw)


def _parse_spec(n: int, item: Any, root: Path, opt_in: bool) -> tuple:
    where = f"instances[{n}]"
    if not isinstance(item, dict):
        raise _err(f"{where}: expected a mapping")
    for k in item:
        if k not in _SPEC_KEYS:
            raise _err(f"{where}: unknown key {k}")
    idx = item.get("index")
    if not _is_int(idx) or not 0 <= idx <= 999:
        raise _err(f"{where}.index: an integer >= 0")
    label = item.get("label")
    if not isinstance(label, str) or not _LABEL_RE.fullmatch(label):
        raise _err(f"{where}.label: 1..20 chars of letters, digits, _ -")
    src = item.get("bot_config")
    if not isinstance(src, str) or not src:
        raise _err(f"{where}.bot_config: required (the bot config this instance runs)")
    modes = item.get("modes", ["quest", "level", "monster"])
    if (not isinstance(modes, list) or not modes
            or not all(isinstance(m, str) and m in MODES for m in modes)):
        raise _err(f"{where}.modes: a non-empty list of modes from {list(MODES)} (never sell)")
    modes = tuple(dict.fromkeys(modes))
    raw = _load_raw(_resolve(root, src), f"{where}.bot_config")
    if "ldplayer_index" in raw and raw["ldplayer_index"] != idx:
        raise _err(f"{where}.bot_config: its ldplayer_index differs from the instance index")
    default = item.get("default_mode")
    if default is None:
        default = raw.get("mode") if raw.get("mode") in modes else modes[0]
    if not isinstance(default, str) or default not in modes:
        raise _err(f"{where}.default_mode: must be one of its modes")
    serial = item.get("adb_serial", "")
    if "adb_serial" in item and (not isinstance(serial, str) or not serial
                                 or any(c.isspace() for c in serial) or len(serial) > 64):
        raise _err(f"{where}.adb_serial: a non-empty serial without spaces (USB serial or ip:port)")
    raw["mode"] = default
    raw["ldplayer_index"] = idx
    if serial:
        raw["adb_serial"] = serial
        raw.pop("adb_port", None)
    else:
        raw["adb_port"] = adb_port(idx)
    bcfg = _validate_bot_merge(raw, f"{where}.bot_config")
    return InstanceSpec(idx, label, src, modes, default, serial), bcfg


def load_control_config(path: str | Path, repo_root: str | Path | None = None) -> ControlConfig:
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    p = Path(path)
    if not p.is_file():
        raise _err("control config file not found")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        raise _err("control config is not valid YAML") from None
    if not isinstance(raw, dict):
        raise _err("control config: top level must be a mapping of key: value")
    for key in raw:
        if key not in _TOP_KEYS:
            raise _err(f"unknown key: {key}")

    mid = raw.get("machine_id")
    if not isinstance(mid, str) or not _MACHINE_RE.fullmatch(mid):
        raise _err("machine_id: required, 1..32 chars of letters, digits, _ . -")
    port = raw.get("port", DEFAULT_PORT)
    if not _is_int(port) or not 1 <= port <= 65535:
        raise _err("port: an integer between 1 and 65535")

    opt = raw.get("main_account_opt_in")
    if opt is not None and opt != OPT_IN_PHRASE:
        raise _err("main_account_opt_in: not the exact opt-in phrase (see configs/control.example.yaml)")
    opt_in = opt == OPT_IN_PHRASE

    items = raw.get("instances")
    if not isinstance(items, list) or not items:
        raise _err("instances: required, a non-empty list of instances the panel may run")
    if len(items) > MAX_INSTANCES:
        raise _err(f"instances: at most {MAX_INSTANCES} entries")
    specs, intervals, ldp, adb_exe = [], {}, None, ""
    for n, item in enumerate(items):
        if isinstance(item, dict) and item.get("index") == MAIN_INDEX and not opt_in:
            raise _err("instances: index 0 is the main account; it needs main_account_opt_in "
                       "with the exact phrase from configs/control.example.yaml")
        spec, bcfg = _parse_spec(n, item, root, opt_in)
        specs.append(spec)
        intervals[spec.index] = bcfg.notify_status_interval_s
        ldp = ldp or bcfg.ldplayer_path
        adb_exe = adb_exe or bcfg.adb_path
    serials = [s.adb_serial for s in specs if s.adb_serial]
    if len(set(serials)) != len(serials):
        raise _err("instances: duplicate adb_serial")
    idxs = [s.index for s in specs]
    if len(set(idxs)) != len(idxs):
        raise _err("instances: duplicate index")
    if MAIN_INDEX in idxs and PILOT_INDEX in idxs:
        raise _err("instances: 0 and 1 are the same account (1 is a clone); list only one of them")
    labels = [s.label for s in specs]
    if len(set(labels)) != len(labels):
        raise _err("instances: duplicate label")

    mp = raw.get("max_parallel", 2)
    if not _is_int(mp) or mp < 1:
        raise _err("max_parallel: an integer >= 1")
    stagger = raw.get("stagger_s", 60)
    if not _is_num(stagger) or stagger < 30:
        raise _err("stagger_s: a number >= 30")
    min_ram = raw.get("min_free_ram_mb", 800)
    if not _is_int(min_ram) or min_ram <= 0:
        raise _err("min_free_ram_mb: an integer > 0")
    start_ram = raw.get("start_min_free_ram_mb", 1000)
    if not _is_int(start_ram) or start_ram < min_ram:
        raise _err("start_min_free_ram_mb: an integer >= min_free_ram_mb")
    prev = raw.get("preview_min_interval_s", 15)
    if not _is_num(prev) or prev < 5:
        raise _err("preview_min_interval_s: a number >= 5")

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
    halt = raw.get("halt_rate_per_h", 6)
    if not _is_int(halt) or halt < 1:
        raise _err("halt_rate_per_h: an integer >= 1")
    storm = raw.get("disconnect_storm", {"n": 5, "window_s": 300})
    if not (isinstance(storm, dict) and set(storm) == {"n", "window_s"}):
        raise _err("disconnect_storm: expected {n: .., window_s: ..}")
    if not _is_int(storm["n"]) or storm["n"] < 1:
        raise _err("disconnect_storm.n: an integer >= 1")
    if not _is_num(storm["window_s"]) or storm["window_s"] <= 0:
        raise _err("disconnect_storm.window_s: a number > 0")
    prefix = raw.get("launch_prefix", [])
    if not (isinstance(prefix, list) and all(isinstance(a, str) and a for a in prefix)):
        raise _err("launch_prefix: expected a list of non-empty strings (default [] = direct)")

    return ControlConfig(
        machine_id=mid, port=port, specs=tuple(specs), main_opt_in=opt_in, max_parallel=mp,
        stagger_s=float(stagger), min_free_ram_mb=min_ram, start_min_free_ram_mb=start_ram,
        preview_min_interval_s=float(prev), repo_root=root, ldplayer_path=ldp or "",
        intervals=intervals, halt_rate_per_h=halt, disconnect_storm_n=storm["n"],
        disconnect_storm_window_s=float(storm["window_s"]), launch_prefix=tuple(prefix),
        backoff_min_s=float(bmin), backoff_max_s=float(bmax), hung_grace_s=float(hung),
        boot_timeout_s=float(boot), stop_grace_s=float(stopg), adb_exe=adb_exe,
        source_path=str(p))
