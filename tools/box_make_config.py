#!/usr/bin/env python3
"""box_make_config: turn a box_probe result into the multi-device config files (stdlib only).

  python tools/box_make_config.py <probe.json> [--out configs/control.local.yaml]
         [--bot-out config/bot.box.local.yaml] [--start-index 10] [--label-prefix box]
         [--only-pass] [--max N] [--machine-id NAME] [--adb-path PATH] [--force]

Writes (a) a control-panel config with one instance per selected phone (index from --start-index, never
0 or 1) and (b) the bot config those instances share. YAML is written by hand as text. An existing file
is never overwritten without --force, and nothing is written unless both files may be written.
Both outputs are git-ignored local files (configs/*.local.yaml, config/*.local.yaml): keep them out of git.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

PROBE_SCHEMA = "box-probe/1"
DEFAULT_PACKAGE = "com.efun.aerxjhw.sea.ld"
DEFAULT_ACTIVITY = "com.efun.lqs.android.MainActivity"
MAX_INSTANCES = 60            # the panel's own limit (bot/control/config.py)
BOT_CONFIG_PATH = "config/bot.box.local.yaml"   # as written into the control config (repo-relative)
ADB_PLACEHOLDER = "EDIT-ME: full path to adb.exe"

_SERIAL_RE = re.compile(r"[A-Za-z0-9._:@\-]{1,64}")
_LABEL_PREFIX_RE = re.compile(r"[A-Za-z0-9_-]{1,18}")
_MACHINE_RE = re.compile(r"[A-Za-z0-9_.-]{1,32}")


class MakeConfigError(Exception):
    """A clean, user-facing error (exit code 2)."""


@dataclass
class Plan:
    control_text: str
    bot_text: str
    selected: list = field(default_factory=list)     # [(index, label, serial)]
    warnings: list = field(default_factory=list)


def _q(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pick_package(devices: list, warnings: list):
    """The (package, activity) most devices use; warns when the selection is mixed."""
    seen = [(d["suggested"]["package"], d["suggested"].get("activity")) for d in devices if d.get("suggested")]
    if not seen:
        warnings.append("warning: no selected device reports the game package; using the defaults")
        return DEFAULT_PACKAGE, DEFAULT_ACTIVITY
    counts = Counter(seen)
    (pkg, act), _ = max(counts.items(), key=lambda kv: (kv[1], -seen.index(kv[0])))
    if len(counts) > 1:
        warnings.append("warning: the phones do not all report the same game package/activity "
                        f"({len(counts)} variants); using the most common one ({pkg}). "
                        "Check the others in the probe report.")
    if pkg == DEFAULT_PACKAGE and act is None:
        act = DEFAULT_ACTIVITY
    return pkg, act


def build(probe: dict, start_index: int = 10, label_prefix: str = "box", only_pass: bool = False,
          max_n: int | None = None, machine_id: str = "box-pc", adb_path: str | None = None) -> Plan:
    if not isinstance(start_index, int) or start_index < 2:
        raise MakeConfigError("--start-index must be 2 or more (instance 0 and 1 are the LDPlayer accounts)")
    if not _LABEL_PREFIX_RE.fullmatch(label_prefix):
        raise MakeConfigError("--label-prefix: 1..18 characters of letters, digits, _ -")
    if not _MACHINE_RE.fullmatch(machine_id):
        raise MakeConfigError("--machine-id: 1..32 characters of letters, digits, _ . -")
    if max_n is not None and max_n < 1:
        raise MakeConfigError("--max must be 1 or more")
    if probe.get("schema") != PROBE_SCHEMA:
        raise MakeConfigError(f"not a box_probe result (expected schema {PROBE_SCHEMA})")

    warnings: list = []
    chosen = []
    for d in probe.get("devices", []):
        if d.get("state") != "device" or not d.get("probed"):
            continue
        if only_pass and d.get("verdict") != "PASS":
            continue
        serial = d.get("serial", "")
        if not isinstance(serial, str) or not _SERIAL_RE.fullmatch(serial):
            warnings.append("warning: a device with an unsafe serial was skipped")
            continue
        chosen.append(d)
    limit = min(MAX_INSTANCES, max_n) if max_n is not None else MAX_INSTANCES
    if len(chosen) > limit:
        if limit == MAX_INSTANCES and (max_n is None or max_n > MAX_INSTANCES):
            warnings.append(f"warning: {len(chosen)} devices selected; the panel allows at most "
                            f"{MAX_INSTANCES}, so only the first {MAX_INSTANCES} are used")
        chosen = chosen[:limit]
    if not chosen:
        raise MakeConfigError("no device to configure (none online and probed"
                              + (", or none with verdict PASS" if only_pass else "") + ")")
    if start_index + len(chosen) - 1 > 999:
        raise MakeConfigError("indexes would go above 999")

    selected = [(start_index + n, f"{label_prefix}{n + 1:02d}", d["serial"]) for n, d in enumerate(chosen)]
    pkg, act = _pick_package(chosen, warnings)

    adb = adb_path if adb_path is not None else probe.get("adb") or "adb"
    if adb.startswith("~"):
        warnings.append("warning: the probe hid your home folder in adb_path; edit adb_path in the bot "
                        "config (or pass --adb-path)")
        adb = ADB_PLACEHOLDER

    bot = ["# Bot config shared by the box phones (generated by tools/box_make_config.py).",
           "# Local file, git-ignored: do not commit. Keep secrets out of it.",
           "# The panel adds adb_serial per phone; only keys that differ from the defaults are listed.",
           f"adb_path: {_q(adb)}"]
    if pkg != DEFAULT_PACKAGE:
        bot.append(f"package: {_q(pkg)}")
    if act and act != DEFAULT_ACTIVITY:
        bot.append(f"activity: {_q(act)}")
    elif pkg != DEFAULT_PACKAGE and not act:
        warnings.append("warning: the launcher activity of the game package is unknown; "
                        "set `activity:` in the bot config by hand")
    bot += ["mode: quest", "runlog_enabled: true", ""]

    ctl = ["# Control panel config for the box phones (generated by tools/box_make_config.py).",
           "# Local file, git-ignored: do not commit. Keep secrets out of it.",
           "# Start the panel with launcher\\Control-Panel.bat; it starts/stops bot processes only.",
           "",
           f"machine_id: {machine_id}",
           "port: 8765",
           "",
           "instances:"]
    for index, label, serial in selected:
        ctl += [f"  - index: {index}",
                f"    label: {label}",
                f"    bot_config: {BOT_CONFIG_PATH}",
                f"    adb_serial: {_q(serial)}",
                "    modes: [quest, level]",
                "    default_mode: quest",
                ""]
    ctl += ["# Fleet limits for a box (phones are light for the PC; the bots are the load)",
            "max_parallel: 5",
            "stagger_s: 30",
            "min_free_ram_mb: 800",
            "start_min_free_ram_mb: 1000",
            "preview_min_interval_s: 30",
            ""]
    return Plan("\n".join(ctl), "\n".join(bot), selected, warnings)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="box_make_config",
                                 description="Turn a box_probe JSON into control + bot configs.")
    ap.add_argument("probe", help="box-probe-<time>.json")
    ap.add_argument("--out", default="configs/control.local.yaml", help="control config to write")
    ap.add_argument("--bot-out", default="config/bot.box.local.yaml", help="bot config to write")
    ap.add_argument("--start-index", type=int, default=10, help="first instance index (default 10; never 0 or 1)")
    ap.add_argument("--label-prefix", default="box", help="label prefix (default box -> box01, box02 ...)")
    ap.add_argument("--only-pass", action="store_true", help="only phones whose probe verdict is PASS")
    ap.add_argument("--max", type=int, default=None, dest="max_n", help="at most N phones")
    ap.add_argument("--machine-id", default="box-pc")
    ap.add_argument("--adb-path", default=None, help="adb path to write (default: the one the probe used)")
    ap.add_argument("--force", action="store_true", help="overwrite existing output files")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    ns = parse_args(argv)
    try:
        try:
            probe = json.loads(Path(ns.probe).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise MakeConfigError("probe file not found") from None
        except (ValueError, OSError):
            raise MakeConfigError("probe file is not valid JSON") from None
        if not isinstance(probe, dict):
            raise MakeConfigError("not a box_probe result")
        plan = build(probe, ns.start_index, ns.label_prefix, ns.only_pass, ns.max_n, ns.machine_id, ns.adb_path)
        out, bot_out = Path(ns.out), Path(ns.bot_out)
        if not ns.force:
            existing = [str(p) for p in (out, bot_out) if p.exists()]
            if existing:
                raise MakeConfigError("refusing to overwrite (use --force): " + ", ".join(existing))
        for p, text in ((out, plan.control_text), (bot_out, plan.bot_text)):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
    except MakeConfigError as e:
        print(f"ERROR: {e}")
        return 2
    for w in plan.warnings:
        print(w)
    print(f"wrote {out}")
    print(f"wrote {bot_out}")
    print(f"{len(plan.selected)} phone(s) configured:")
    for index, label, serial in plan.selected:
        print(f"  index {index}  {label}  {serial}")
    print("Next: read docs/box-runbook.md before starting any bot (one phone first).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
