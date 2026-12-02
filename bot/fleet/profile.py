"""Per-instance character profile (D37): class, gender, name, faction.

Only matters when an account is created. `random` (class / gender) is resolved ONCE per instance
with a seeded RNG and stored in runtime/fleet/<i>/profile.json; it is never re-rolled. Faction is
the user's own choice made by hand in the game: it is `none` (the bot halts at the faction screen
and alerts) or an explicit value, never random.
"""
from __future__ import annotations

import json
import os
import random

from bot.config import CHAR_CLASSES, CHAR_GENDERS, FACTIONS
from bot.fleet.errors import FleetConfigError, FleetError

PROFILE_KEYS = ("char_class", "char_gender", "char_name", "faction")
DEFAULT_PROFILE = {"char_class": "random", "char_gender": "random", "char_name": "random",
                   "faction": "none"}


def validate_profile(d, label: str) -> dict:
    """Check a (partial) profile mapping; returns a clean copy."""
    if not isinstance(d, dict):
        raise FleetConfigError(f"{label}: expected a mapping")
    out = {}
    for k, v in d.items():
        if k not in PROFILE_KEYS:
            raise FleetConfigError(f"{label}: unknown key {k}")
        if k == "char_class":
            ok = isinstance(v, str) and v in CHAR_CLASSES + ("random",)
        elif k == "char_gender":
            ok = isinstance(v, str) and v in CHAR_GENDERS + ("random",)
        elif k == "faction":
            ok = isinstance(v, str) and v in FACTIONS  # no 'random': the user picks by hand
        else:
            ok = isinstance(v, str) and 1 <= len(v) <= 20 and all(ord(c) >= 32 for c in v)
        if not ok:
            raise FleetConfigError(f"{label}.{k}: invalid value")
        out[k] = v
    return out


def _load_stored(path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != set(PROFILE_KEYS):
            raise ValueError
        clean = validate_profile(data, "profile")
        if clean["char_class"] == "random" or clean["char_gender"] == "random":
            raise ValueError  # an unresolved choice must never be in the store
    except (OSError, ValueError, FleetConfigError):
        raise FleetError("profile_invalid") from None
    return clean


def resolve_profile(cfg, i: int, cli: dict | None = None) -> dict:
    """The resolved profile of instance `i`: the stored one, else resolve now and store it.

    Precedence when resolving: cli values > overrides[i] > profiles.default > built-in default.
    A stored profile wins over everything; cli values that disagree with it are refused.
    """
    cfg.check_allowed(i)
    path = cfg.paths.profile(i)
    cli = {k: v for k, v in (cli or {}).items() if v is not None}
    if path.exists():
        stored = _load_stored(path)
        if any(stored.get(k) != v for k, v in cli.items() if v != "random"):
            raise FleetError("profile_locked")
        return stored
    declared = {**DEFAULT_PROFILE, **cfg.profile, **cfg.profile_overrides.get(i, {}), **cli}
    rng = random.Random(f"{cfg.profile_seed}:{cfg.machine_id}:{i}")
    cls_draw = rng.choice(CHAR_CLASSES)  # fixed draw order keeps a result independent of others
    gender_draw = rng.choice(CHAR_GENDERS)
    if declared["char_class"] == "random":
        declared["char_class"] = cls_draw
    if declared["char_gender"] == "random":
        declared["char_gender"] = gender_draw
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({k: declared[k] for k in PROFILE_KEYS}), encoding="utf-8")
    os.replace(tmp, path)
    return {k: declared[k] for k in PROFILE_KEYS}
