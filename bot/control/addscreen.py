"""Add a box phone to the control config from the panel (docs/panel-overview-design.md §5).

Inputs are validated against closed lists (connected-but-unregistered adb serials, bot configs
matching config/bot.box*.yaml, modes); no path or serial typed by the user is trusted. The yaml is
rewritten via a temp file that must load with the normal loader, the old file is kept as `.bak`.
The running panel does not pick the new screen up until it is restarted.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable

import yaml

from bot.config import MODES
from bot.control.config import MAIN_INDEX, MAX_INSTANCES, PILOT_INDEX, load_control_config

MIN_INDEX = 10  # 0 is the main account, 1 its clone, 2..9 are LDPlayer instances
MAX_INDEX = 999
DEFAULT_MODES = ["quest", "level"]
_LABEL_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")
_KEYS = {"index", "label", "serial", "bot_config", "modes"}


def bot_configs(root: Path) -> list:
    d = Path(root) / "config"
    names = sorted(p.name for p in d.glob("bot.box*.yaml") if ".example." not in p.name)
    return [f"config/{n}" for n in names]


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def options(cfg, devices: Callable[[], set]) -> dict:
    try:
        connected = set(devices())
    except Exception:
        connected = None
    used = {s.adb_serial for s in cfg.specs if s.adb_serial}
    taken = set(cfg.active)
    nxt = next((i for i in range(MIN_INDEX, MAX_INDEX + 1) if i not in taken), None)
    return {"serials": None if connected is None else sorted(connected - used),
            "bot_configs": bot_configs(cfg.repo_root), "next_index": nxt,
            "modes": [m for m in MODES if m != "sell"], "default_modes": DEFAULT_MODES}


def add_screen(cfg, devices: Callable[[], set], body) -> tuple:
    """-> (ok, reason). Never writes unless every check passed and the new file loads."""
    if not isinstance(body, dict) or set(body) - _KEYS:
        return False, "bad_request"
    idx = body.get("index")
    if not _is_int(idx) or idx in (MAIN_INDEX, PILOT_INDEX) or not MIN_INDEX <= idx <= MAX_INDEX:
        return False, "bad_index"
    if idx in cfg.active:
        return False, "index_taken"
    label = body.get("label")
    if not isinstance(label, str) or not _LABEL_RE.fullmatch(label):
        return False, "bad_label"
    if label in {s.label for s in cfg.specs}:
        return False, "label_taken"
    serial = body.get("serial")
    if not isinstance(serial, str) or not serial:
        return False, "bad_serial"
    if serial in {s.adb_serial for s in cfg.specs}:
        return False, "serial_taken"
    src = body.get("bot_config")
    if not isinstance(src, str) or src not in bot_configs(cfg.repo_root):
        return False, "bad_bot_config"
    modes = body.get("modes", DEFAULT_MODES)
    allowed = [m for m in MODES if m != "sell"]
    if (not isinstance(modes, list) or not modes
            or not all(isinstance(m, str) and m in allowed for m in modes)):
        return False, "bad_modes"
    if len(cfg.specs) >= MAX_INSTANCES:
        return False, "too_many"
    try:
        connected = set(devices())
    except Exception:
        return False, "adb_unavailable"
    if serial not in connected:
        return False, "serial_not_connected"
    path = Path(cfg.source_path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["instances"].append({"index": idx, "label": label, "bot_config": src,
                                 "adb_serial": serial, "modes": list(dict.fromkeys(modes)),
                                 "default_mode": modes[0]})
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    except Exception:
        return False, "write_failed"
    try:
        load_control_config(tmp, repo_root=cfg.repo_root)
    except Exception:
        tmp.unlink(missing_ok=True)
        return False, "config_invalid"
    try:
        bak = path.with_name(path.name + ".bak")
        bak.write_bytes(path.read_bytes())
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        return False, "write_failed"
    return True, None
