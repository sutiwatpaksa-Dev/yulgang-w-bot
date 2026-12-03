#!/usr/bin/env python3
"""box_probe: READ-ONLY readiness probe for a box of real Android phones (see docs/box-runbook.md).

Standard library only (no numpy / cv2 / yaml): it must run with plain Python + adb on any PC.
It never sends a tap or a key, never changes a setting, never installs, never restarts a phone.
Every adb call goes through `check_argv` (a whitelist); anything else raises WhitelistError.

  python tools/box_probe.py [--adb PATH] [--serial S ...] [--limit N] [--parallel K] [--shots N] [--out DIR]

Writes <out>/box-probe-<UTC timestamp>.json (full data) and .txt (human report, ends with VERDICT lines).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

SCHEMA = "box-probe/1"
DEFAULT_PACKAGE = "com.efun.aerxjhw.sea.ld"
DEFAULT_ACTIVITY = "com.efun.lqs.android.MainActivity"
PACKAGE_MARKERS = ("efun", "aerxjhw")     # kept for the report wording; matching uses is_game_package
_GAME_PACKAGE_RE = re.compile(r"^com\.efun\.|aerxjhw", re.IGNORECASE)


def is_game_package(name: str) -> bool:
    """The game's packages: the `com.efun.` vendor prefix or the game id `aerxjhw`. NOT a loose substring:
    the first real box run matched the system package `com.test.LTEfunctionality` on "efun"."""
    return bool(_GAME_PACKAGE_RE.search(name))
TARGET_SIZE = "1600x900"      # only ever printed in hints for a human; never sent by this tool
TARGET_DENSITY = "240"

CALL_TIMEOUT_S = 15.0
SCREENCAP_TIMEOUT_S = 30.0
PARALLEL_ROUNDS = 3
HOT_C = 42.0
SLOW_MS = 1500.0
ASPECT_TOLERANCE = 0.01

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


# ---------------------------------------------------------------------------------------------
# errors, runner
# ---------------------------------------------------------------------------------------------
class WhitelistError(RuntimeError):
    """An adb call that is not one of the allowed read-only forms."""


class CommandTimeout(Exception):
    """A subprocess exceeded its timeout."""


class AdbNotFound(Exception):
    """The adb executable could not be started."""


class ProbeError(RuntimeError):
    """The probe cannot continue (for example `adb devices` failed)."""


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: bytes
    stderr: bytes


Runner = Callable[[list, float], RunResult]


def default_runner(argv: list, timeout: float) -> RunResult:
    flags = 0x08000000 if os.name == "nt" else 0     # CREATE_NO_WINDOW
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired as e:
        raise CommandTimeout(f"timeout after {timeout:g}s") from e
    except (FileNotFoundError, PermissionError, OSError) as e:
        raise AdbNotFound(str(argv[0])) from e
    return RunResult(p.returncode, p.stdout, p.stderr)


# ---------------------------------------------------------------------------------------------
# whitelist
# ---------------------------------------------------------------------------------------------
_SERIAL_RE = re.compile(r"[A-Za-z0-9._:@\-]{1,64}")
_PROP_RE = re.compile(r"[A-Za-z0-9_.\-]{1,80}")
_PKG_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,127}")
_PROP, _PKG = object(), object()    # placeholders in the table below

# the ONLY shell forms (after `adb -s <serial> shell`), plus the two exec-out/global forms in check_argv
_SHELL_FORMS = (
    ("getprop", _PROP),
    ("wm", "size"),
    ("wm", "density"),
    ("pm", "list", "packages"),
    ("cmd", "package", "resolve-activity", "--brief", _PKG),
    ("dumpsys", "battery"),
    ("dumpsys", "window"),
    ("settings", "get", "global", "stay_on_while_plugged_in"),
    ("settings", "get", "system", "screen_off_timeout"),
)


def _form_matches(form: tuple, args: list) -> bool:
    if len(form) != len(args):
        return False
    for want, got in zip(form, args):
        if want is _PROP:
            if not _PROP_RE.fullmatch(got):
                return False
        elif want is _PKG:
            if not _PKG_RE.fullmatch(got):
                return False
        elif want != got:
            return False
    return True


def check_argv(argv) -> None:
    """Raise WhitelistError unless argv is exactly one of the allowed read-only adb forms."""
    if not isinstance(argv, (list, tuple)) or len(argv) < 2 or not all(isinstance(a, str) for a in argv):
        raise WhitelistError(f"not an adb command: {argv!r}")
    rest = list(argv[1:])
    if rest in (["devices"], ["version"]):
        return
    if len(rest) >= 3 and rest[0] == "-s" and _SERIAL_RE.fullmatch(rest[1]):
        body = rest[2:]
        if body in (["exec-out", "screencap", "-p"], ["exec-out", "screencap"]):   # PNG and raw capture
            return
        if body[0] == "shell" and any(_form_matches(f, body[1:]) for f in _SHELL_FORMS):
            return
    raise WhitelistError(f"adb call not allowed (read-only whitelist): {' '.join(map(str, argv))}")


@dataclass
class CallResult:
    rc: int
    out: bytes
    err: str
    ms: float
    error: str | None      # None when rc == 0 and no timeout

    @property
    def ok(self) -> bool:
        return self.error is None

    def text(self) -> str:
        return self.out.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def _short(text: str, n: int = 120) -> str:
    text = "".join(c if c.isprintable() else " " for c in text)
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n] + "..."


class Adb:
    """The only way this tool reaches adb: whitelist first, then the runner, with timing."""

    def __init__(self, exe: str, runner: Runner, timer: Callable[[], float]):
        self.exe = exe
        self._run = runner
        self._timer = timer

    def call(self, args: list, timeout: float = CALL_TIMEOUT_S) -> CallResult:
        argv = [self.exe] + list(args)
        check_argv(argv)
        t0 = self._timer()
        try:
            r = self._run(argv, timeout)
        except CommandTimeout:
            return CallResult(-1, b"", "", (self._timer() - t0) * 1000.0, f"timeout after {timeout:g}s")
        ms = (self._timer() - t0) * 1000.0
        err = r.stderr.decode("utf-8", "replace")
        error = None if r.returncode == 0 else f"rc={r.returncode}: {_short(err) or 'no stderr'}"
        return CallResult(r.returncode, r.stdout, err, ms, error)

    def shell(self, serial: str, *words: str) -> CallResult:
        return self.call(["-s", serial, "shell", *words])


# ---------------------------------------------------------------------------------------------
# parsers
# ---------------------------------------------------------------------------------------------
def parse_png_header(data: bytes):
    """(width, height) from the PNG signature + IHDR chunk, or None when it is not a PNG header."""
    if len(data) < 24 or not data.startswith(_PNG_MAGIC) or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    if w <= 0 or h <= 0:
        return None
    return w, h


def parse_devices(text: str) -> list:
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and not line.startswith(("*", "List of")):
            out.append((parts[0], parts[1]))
    return out


def _size(s):
    m = re.fullmatch(r"(\d+)x(\d+)", s.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def parse_wm_size(text: str) -> dict:
    res = {"physical": None, "override": None}
    for line in text.splitlines():
        m = re.match(r"\s*(Physical|Override) size:\s*(\S+)", line)
        if m:
            res[m.group(1).lower()] = _size(m.group(2))
    return res


def parse_wm_density(text: str) -> dict:
    res = {"physical": None, "override": None}
    for line in text.splitlines():
        m = re.match(r"\s*(Physical|Override) density:\s*(\d+)", line)
        if m:
            res[m.group(1).lower()] = int(m.group(2))
    return res


_BATTERY_STATUS = {1: "unknown", 2: "charging", 3: "discharging", 4: "not charging", 5: "full"}


def parse_battery(text: str) -> dict:
    def num(key):
        m = re.search(rf"^\s*{key}:\s*(-?\d+)", text, re.M)
        return int(m.group(1)) if m else None

    def flag(key):
        m = re.search(rf"^\s*{key}:\s*(true|false)", text, re.M)
        return None if not m else m.group(1) == "true"

    temp = num("temperature")
    status = num("status")
    # tenths of a degree. A phone that cannot read its sensor reports 0 or a large negative number
    # (seen: -200 on 20 phones at once): that is "unknown", not -20.0 C.
    temp_ok = temp is not None and 0 < temp < 1000
    return {"level": num("level"),
            "status": _BATTERY_STATUS.get(status, str(status)) if status is not None else None,
            "temperature_c": round(temp / 10.0, 1) if temp_ok else None,
            "usb_powered": flag("USB powered"), "ac_powered": flag("AC powered"),
            "wireless_powered": flag("Wireless powered")}


def parse_resolve_activity(text: str, package: str):
    """The launcher activity (full class name) from `cmd package resolve-activity --brief`, or None."""
    for line in reversed(text.splitlines()):
        line = line.strip()
        if "/" in line and " " not in line:
            pkg, _, cls = line.partition("/")
            if cls.startswith("."):
                cls = (pkg or package) + cls
            return cls or None
    return None


def parse_focus(text: str):
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^\s}]+)\}", text)
    return m.group(1) if m else None


def is_16_9(w: int, h: int) -> bool:
    long_, short = max(w, h), min(w, h)
    if short <= 0:
        return False
    return abs(long_ / short - 16 / 9) / (16 / 9) <= ASPECT_TOLERANCE


def _fmt(size) -> str | None:
    return f"{size[0]}x{size[1]}" if size else None


# ---------------------------------------------------------------------------------------------
# per-device probe
# ---------------------------------------------------------------------------------------------
def capture(adb: Adb, serial: str) -> dict:
    r = adb.call(["-s", serial, "exec-out", "screencap", "-p"], SCREENCAP_TIMEOUT_S)
    shot = {"ok": False, "bytes": len(r.out), "ms": round(r.ms, 1), "width": None, "height": None,
            "error": r.error}
    if r.ok:
        size = parse_png_header(r.out)
        if size is None:
            shot["error"] = f"not a valid PNG ({len(r.out)} bytes)"
        else:
            shot.update(ok=True, width=size[0], height=size[1])
    return shot


def parse_raw_header(data: bytes):
    """(width, height, header_size) of a raw `screencap` blob, or None. Android 9 and older write a
    12-byte header (w, h, format), Android 10+ a 16-byte one (w, h, format, colour space); the pixels
    are RGBA, 4 bytes each, so the length tells which header it is."""
    if len(data) < 12:
        return None
    w, h = struct.unpack("<II", data[:8])
    if not (1 <= w <= 10000 and 1 <= h <= 10000):
        return None
    for header in (16, 12):
        if len(data) == header + w * h * 4:
            return w, h, header
    return None


def capture_raw(adb: Adb, serial: str) -> dict:
    r = adb.call(["-s", serial, "exec-out", "screencap"], SCREENCAP_TIMEOUT_S)
    shot = {"ok": False, "bytes": len(r.out), "ms": round(r.ms, 1), "width": None, "height": None,
            "header": None, "error": r.error}
    if r.ok:
        parsed = parse_raw_header(r.out)
        if parsed is None:
            shot["error"] = f"not a valid raw capture ({len(r.out)} bytes)"
        else:
            shot.update(ok=True, width=parsed[0], height=parsed[1], header=parsed[2])
    shot["bytes"] = len(r.out)
    return shot


def _series_stats(shots: list) -> dict:
    good = [s for s in shots if s["ok"]]
    ms = [s["ms"] for s in good]
    last = good[-1] if good else None
    return {"shots": shots, "ok_count": len(good), "fail_count": len(shots) - len(good),
            "min_ms": round(min(ms), 1) if ms else None,
            "avg_ms": round(sum(ms) / len(ms), 1) if ms else None,
            "max_ms": round(max(ms), 1) if ms else None,
            "bytes_avg": int(sum(s["bytes"] for s in good) / len(good)) if good else None,
            "width": last["width"] if last else None, "height": last["height"] if last else None,
            "header": last.get("header") if last else None}


def _empty_device(serial: str, state: str, probed: bool = False) -> dict:
    return {"serial": serial, "state": state, "probed": probed, "model": None, "brand": None,
            "android": None, "abi": None, "abilist": None, "screen": None, "density": None,
            "packages_matching": [], "has_default_package": False, "activities": {}, "suggested": None,
            "battery": None, "stay_awake": None, "focus": None, "screencap": None, "screencap_raw": None,
            "parallel": None,
            "errors": [], "verdict": None, "reasons": [], "hints": []}


def probe_device(adb: Adb, serial: str, state: str, shots: int, raw_shots: int = 2) -> dict:
    d = _empty_device(serial, state, probed=True)
    errors = d["errors"]

    def ask(label, *words):
        r = adb.shell(serial, *words)
        if not r.ok:
            errors.append(f"{label}: {r.error}")
            return None
        return r.text()

    def prop(key):
        t = ask(f"getprop {key}", "getprop", key)
        t = t.strip() if t is not None else None
        return t or None

    d["model"] = prop("ro.product.model")
    d["brand"] = prop("ro.product.brand")
    d["android"] = {"release": prop("ro.build.version.release"), "sdk": prop("ro.build.version.sdk")}
    d["abi"] = prop("ro.product.cpu.abi")
    d["abilist"] = prop("ro.product.cpu.abilist")

    sz_text = ask("wm size", "wm", "size")
    sz = parse_wm_size(sz_text) if sz_text is not None else {"physical": None, "override": None}
    eff = sz["override"] or sz["physical"]
    d["screen"] = {
        "physical": _fmt(sz["physical"]), "override": _fmt(sz["override"]), "effective": _fmt(eff),
        "orientation": (None if not eff else "landscape" if eff[0] > eff[1]
                        else "portrait" if eff[0] < eff[1] else "square"),
        "aspect": round(max(eff) / min(eff), 3) if eff else None,
        "is_16_9": is_16_9(*eff) if eff else None}
    den_text = ask("wm density", "wm", "density")
    d["density"] = parse_wm_density(den_text) if den_text is not None else {"physical": None, "override": None}

    pk_text = ask("pm list packages", "pm", "list", "packages")
    if pk_text is not None:
        pkgs = [ln.split(":", 1)[1].strip() for ln in pk_text.splitlines() if ln.startswith("package:")]
        d["packages_matching"] = [p for p in pkgs if is_game_package(p)]
    d["has_default_package"] = DEFAULT_PACKAGE in d["packages_matching"]
    for pkg in d["packages_matching"]:
        t = ask(f"resolve-activity {pkg}", "cmd", "package", "resolve-activity", "--brief", pkg)
        act = parse_resolve_activity(t, pkg) if t is not None else None
        if act:
            d["activities"][pkg] = act
    pick = (DEFAULT_PACKAGE if d["has_default_package"]
            else next((p for p in d["packages_matching"] if p in d["activities"]),
                      d["packages_matching"][0] if d["packages_matching"] else None))
    if pick:
        d["suggested"] = {"package": pick, "activity": d["activities"].get(pick)}

    bat_text = ask("dumpsys battery", "dumpsys", "battery")
    d["battery"] = parse_battery(bat_text) if bat_text is not None else None
    d["stay_awake"] = _stay_awake(ask("settings stay_on", "settings", "get", "global",
                                      "stay_on_while_plugged_in"),
                                  ask("settings screen_off_timeout", "settings", "get", "system",
                                      "screen_off_timeout"), d["battery"])
    win = ask("dumpsys window", "dumpsys", "window")
    d["focus"] = parse_focus(win) if win is not None else None

    d["screencap"] = _series_stats([capture(adb, serial) for _ in range(max(1, shots))])
    # raw (uncompressed) capture: information only, never part of the verdict
    d["screencap_raw"] = (_series_stats([capture_raw(adb, serial) for _ in range(raw_shots)])
                          if raw_shots > 0 else None)
    return d


def _stay_awake(stay_text, timeout_text, battery) -> dict:
    value = None
    if stay_text is not None:
        s = stay_text.strip()
        value = int(s) if re.fullmatch(r"\d+", s) else 0       # "null" = never set = 0
    timeout = None
    if timeout_text is not None and re.fullmatch(r"\d+", timeout_text.strip()):
        timeout = int(timeout_text.strip())
    ok = None
    if value is not None:
        mask = 0
        if battery:
            mask = ((1 if battery.get("ac_powered") else 0) | (2 if battery.get("usb_powered") else 0)
                    | (4 if battery.get("wireless_powered") else 0))
        ok = bool(value & mask) if mask else value > 0
    return {"stay_on_while_plugged_in": value, "screen_off_timeout_ms": timeout, "ok": ok}


# ---------------------------------------------------------------------------------------------
# parallel screencap test
# ---------------------------------------------------------------------------------------------
def parallel_test(adb: Adb, serials: list, rounds: int = PARALLEL_ROUNDS) -> dict:
    """Capture on all `serials` at the same time, `rounds` times each. {serial: stats}."""
    def work(serial):
        return serial, _series_stats([capture(adb, serial) for _ in range(rounds)])

    with ThreadPoolExecutor(max_workers=len(serials)) as pool:
        return dict(pool.map(work, serials))


# ---------------------------------------------------------------------------------------------
# verdict
# ---------------------------------------------------------------------------------------------
def compute_verdict(d: dict) -> None:
    """Fill d['verdict'], d['reasons'], d['hints'] (FAIL > WARN > PASS)."""
    fails, warns, hints = [], [], []
    serial = d["serial"]
    if d["state"] == "not_listed":
        d.update(verdict="FAIL", reasons=["serial is not listed by `adb devices`"], hints=[])
        return
    if d["state"] != "device":
        tip = " (accept the USB debugging prompt on the phone)" if d["state"] == "unauthorized" else ""
        d.update(verdict="FAIL", reasons=[f"state is {d['state']}{tip}"], hints=[])
        return
    if not d["probed"]:
        d.update(verdict="SKIP", reasons=["not probed (--limit)"], hints=[])
        return

    cap = d["screencap"]
    if cap["ok_count"] == 0:
        fails.append("screencap does not work (no valid PNG in any attempt)")
    if not d["packages_matching"]:
        fails.append("game not installed (no package matching efun / aerxjhw)")

    scr = d["screen"]
    cap_known = cap["width"] is not None
    bad_wm = scr["is_16_9"] is False
    bad_cap = cap_known and not is_16_9(cap["width"], cap["height"])
    if bad_wm or bad_cap:
        seen = f"screencap {cap['width']}x{cap['height']}" if bad_cap else f"wm {scr['effective']}"
        warns.append(f"screen is not 16:9 ({seen}); the bot needs 16:9 (reference 1600x900)")
        hints += [f"adb -s {serial} shell wm size {TARGET_SIZE}",
                  f"adb -s {serial} shell wm density {TARGET_DENSITY}",
                  f"adb -s {serial} shell wm size reset",
                  f"adb -s {serial} shell wm density reset"]

    sug = d["suggested"]
    if d["packages_matching"] and not d["has_default_package"] and sug:
        warns.append(f"package differs from the default {DEFAULT_PACKAGE} (found: "
                     f"{', '.join(d['packages_matching'])})")
        hints.append(f'package: "{sug["package"]}"')
        if sug.get("activity"):
            hints.append(f'activity: "{sug["activity"]}"')
    elif d["has_default_package"] and sug and sug.get("activity") and sug["activity"] != DEFAULT_ACTIVITY:
        warns.append(f"launcher activity differs from the default {DEFAULT_ACTIVITY}")
        hints.append(f'activity: "{sug["activity"]}"')

    bat = d["battery"]
    if bat and bat["temperature_c"] is not None and bat["temperature_c"] > HOT_C:
        warns.append(f"battery temperature {bat['temperature_c']} C > {HOT_C:g} C")
    if d["stay_awake"] and d["stay_awake"]["ok"] is False:
        warns.append("stay-awake while plugged in is off (the screen may sleep; see runbook)")
    if cap["avg_ms"] is not None and cap["avg_ms"] > SLOW_MS:
        warns.append(f"screencap avg {cap['avg_ms']:.0f} ms > {SLOW_MS:.0f} ms")
    par = d["parallel"]
    if par and par["fail_count"] > 0:
        warns.append(f"parallel screencap: {par['fail_count']} failure(s) in {par['rounds']} rounds")
    if cap["fail_count"] and cap["ok_count"]:
        warns.append(f"{cap['fail_count']} of {len(cap['shots'])} sequential screencaps failed")

    d["verdict"] = "FAIL" if fails else "WARN" if warns else "PASS"
    d["reasons"] = fails + warns
    d["hints"] = hints


# ---------------------------------------------------------------------------------------------
# redaction of the home directory
# ---------------------------------------------------------------------------------------------
def _home_patterns() -> list:
    pats = []
    try:
        home = str(Path.home())
    except Exception:
        return pats
    if home and home not in ("/", "\\"):
        for variant in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
            pats.append(re.compile(re.escape(variant) + r"(?=[\\/]|$|\W)", re.I))
    return pats


def redact(value):
    """Replace the user's home directory by ~ in every string of a nested structure."""
    pats = _home_patterns()

    def go(v):
        if isinstance(v, str):
            for p in pats:
                v = p.sub("~", v)
            return v
        if isinstance(v, list):
            return [go(x) for x in v]
        if isinstance(v, dict):
            return {k: go(x) for k, x in v.items()}
        return v
    return go(value)


# ---------------------------------------------------------------------------------------------
# the whole probe
# ---------------------------------------------------------------------------------------------
def run_probe(adb_exe: str, runner: Runner, timer: Callable[[], float], serials=None, limit=None,
              parallel=None, shots: int = 5, now: Callable[[], datetime] | None = None,
              log: Callable[[str], None] = lambda s: None, raw_shots: int = 2) -> dict:
    adb = Adb(adb_exe, runner, timer)
    ver = adb.call(["version"])
    version = ver.text().strip().splitlines()[0] if ver.ok and ver.text().strip() else None
    r = adb.call(["devices"])
    if not r.ok:
        raise ProbeError(f"`adb devices` failed: {r.error}")
    listed = parse_devices(r.text())
    wanted = list(serials or [])
    if wanted:
        listed = [(s, st) for s, st in listed if s in wanted]
    log(f"adb lists {len(listed)} device(s)")

    devices, ready_seen = [], 0
    for serial, state in listed:
        if state != "device":
            d = _empty_device(serial, state)
        elif limit is not None and ready_seen >= limit:
            d = _empty_device(serial, state)
        else:
            ready_seen += 1
            log(f"probing {serial} ({ready_seen})")
            d = probe_device(adb, serial, state, shots, raw_shots)
        devices.append(d)
    for s in wanted:
        if s not in [x["serial"] for x in devices]:
            devices.append(_empty_device(s, "not_listed"))

    candidates = [d for d in devices if d["probed"] and d["screencap"]["ok_count"] > 0]
    k = min(4, len(candidates)) if parallel is None else min(parallel, len(candidates))
    par = {"ran": False, "devices": 0, "serials": [], "rounds": PARALLEL_ROUNDS, "avg_ms": None,
           "failures_total": 0}
    if k >= 2:
        chosen = candidates[:k]
        log(f"parallel screencap on {k} devices")
        stats = parallel_test(adb, [d["serial"] for d in chosen])
        allms = []
        for d in chosen:
            st = stats[d["serial"]]
            d["parallel"] = {"avg_ms": st["avg_ms"], "max_ms": st["max_ms"], "fail_count": st["fail_count"],
                             "failures": st["fail_count"], "rounds": PARALLEL_ROUNDS,
                             "errors": [s["error"] for s in st["shots"] if s["error"]]}
            par["failures_total"] += st["fail_count"]
            if st["avg_ms"] is not None:
                allms.append(st["avg_ms"])
        par.update(ran=True, devices=k, serials=[d["serial"] for d in chosen],
                   avg_ms=round(sum(allms) / len(allms), 1) if allms else None)
    else:
        par["devices"] = k

    for d in devices:
        compute_verdict(d)
    when = (now or (lambda: datetime.now(timezone.utc)))()
    result = {"schema": SCHEMA, "generated_utc": when.isoformat(), "python": sys.version.split()[0],
              "adb": adb_exe, "adb_version": version, "options": {
                  "serials": wanted, "limit": limit, "parallel": parallel, "shots": shots,
                  "raw_shots": raw_shots},
              "devices": devices, "parallel": par}
    return redact(result)


# ---------------------------------------------------------------------------------------------
# text report
# ---------------------------------------------------------------------------------------------
def _ms(v):
    return "n/a" if v is None else f"{v:.0f} ms"


def render_text(res: dict) -> str:
    L = []
    L.append("BOX PROBE REPORT (read-only: this tool sent no taps and changed nothing)")
    L.append(f"generated (UTC): {res['generated_utc']}")
    L.append(f"adb: {res['adb']}  ({res['adb_version'] or 'version unknown'})")
    devs = res["devices"]
    ready = [d for d in devs if d["state"] == "device"]
    probed = [d for d in devs if d["probed"]]
    L.append(f"devices listed: {len(devs)}  ready: {len(ready)}  probed in detail: {len(probed)}")
    par = res["parallel"]
    if par["ran"]:
        L.append(f"parallel screencap test: {par['devices']} devices at once x {par['rounds']} rounds, "
                 f"avg {_ms(par['avg_ms'])}, failures {par['failures_total']}")
    else:
        L.append("parallel screencap test: not run (needs 2 or more devices with a working screencap)")
    L.append("")
    for d in devs:
        L.append(f"=== {d['serial']}  [{d['state']}] ===")
        if not d["probed"]:
            L.append("  (not probed)")
        else:
            an = d["android"] or {}
            L.append(f"  model: {d['model']}  brand: {d['brand']}  android: {an.get('release')} "
                     f"(SDK {an.get('sdk')})")
            L.append(f"  cpu abi: {d['abi']}  abilist: {d['abilist']}")
            s = d["screen"]
            L.append(f"  screen: physical {s['physical']}  override {s['override']}  effective "
                     f"{s['effective']}  {s['orientation']}  aspect {s['aspect']}  16:9: {s['is_16_9']}")
            L.append(f"  density: physical {d['density']['physical']}  override {d['density']['override']}")
            pk = ", ".join(d["packages_matching"]) or "none"
            L.append(f"  game packages (efun/aerxjhw): {pk}  default {DEFAULT_PACKAGE} present: "
                     f"{d['has_default_package']}")
            for p, a in d["activities"].items():
                L.append(f"  launcher activity of {p}: {a}")
            b = d["battery"]
            if b:
                temp = f"{b['temperature_c']} C" if b["temperature_c"] is not None else "temperature n/a"
                L.append(f"  battery: {b['level']}%  {b['status']}  {temp}")
            sa = d["stay_awake"]
            L.append(f"  stay-awake (plugged in): {sa['stay_on_while_plugged_in']}  ok: {sa['ok']}  "
                     f"screen-off timeout: {sa['screen_off_timeout_ms']} ms")
            L.append(f"  window focus: {d['focus']}")
            c = d["screencap"]
            L.append(f"  screencap x{len(c['shots'])}: ok {c['ok_count']}  failed {c['fail_count']}  "
                     f"min/avg/max {_ms(c['min_ms'])} / {_ms(c['avg_ms'])} / {_ms(c['max_ms'])}  "
                     f"{c['width']}x{c['height']}  ~{c['bytes_avg']} bytes")
            for sh in c["shots"]:
                if sh["error"]:
                    L.append(f"    screencap error: {sh['error']}")
            rc = d.get("screencap_raw")
            if rc:
                L.append(f"  screencap raw x{len(rc['shots'])}: ok {rc['ok_count']}  failed {rc['fail_count']}  "
                         f"avg {_ms(rc['avg_ms'])}  {rc['width']}x{rc['height']}  ~{rc['bytes_avg']} bytes  "
                         f"header {rc['header']}")
                if (rc["ok_count"] and c["avg_ms"] is not None and rc["avg_ms"] is not None
                        and rc["avg_ms"] < 0.7 * c["avg_ms"]):
                    L.append(f"  info: raw capture is faster ({_ms(rc['avg_ms'])} vs {_ms(c['avg_ms'])} PNG): "
                             "worth supporting in the bot's driver")
            if d["parallel"]:
                p = d["parallel"]
                L.append(f"  parallel: avg {_ms(p['avg_ms'])}  max {_ms(p['max_ms'])}  failures {p['failures']}")
            for e in d["errors"]:
                L.append(f"  error: {e}")
        L.append(f"  verdict: {d['verdict']}")
        for r in d["reasons"]:
            L.append(f"    - {r}")
        cmds = [h for h in d["hints"] if h.startswith("adb ")]
        cfg = [h for h in d["hints"] if not h.startswith("adb ")]
        if cmds:
            L.append("  commands a human could run LATER (NOT run by this tool; try one phone first; "
                     "the last two undo):")
            L += [f"    {c}" for c in cmds]
        if cfg:
            L.append("  config lines to use in the bot config for this phone:")
            L += [f"    {c}" for c in cfg]
        L.append("")

    counts = {v: sum(1 for d in devs if d["verdict"] == v) for v in ("PASS", "WARN", "FAIL", "SKIP")}
    L.append("--- สรุปภาษาไทย ---")
    L.append(f"พบอุปกรณ์ {len(devs)} เครื่อง พร้อมใช้ {len(ready)} เครื่อง ตรวจละเอียด {len(probed)} เครื่อง")
    L.append(f"ผล: PASS {counts['PASS']}  WARN {counts['WARN']}  FAIL {counts['FAIL']}  ข้าม {counts['SKIP']}")
    L.append("เครื่องมือนี้อ่านค่าอย่างเดียว ไม่ได้แตะหน้าจอ ไม่ได้ตั้งค่า ไม่ได้ติดตั้งหรือรีสตาร์ทอะไร")
    L.append("PASS = พร้อมลองต่อ / WARN = ต้องดูเหตุผล (เช่น จอไม่ใช่ 16:9, ร้อน, จอดับ) / "
             "FAIL = ยังใช้ไม่ได้ (ไม่เห็นเครื่อง, ยังไม่อนุญาต USB debugging, ไม่ได้ติดตั้งเกม, screencap ไม่ได้)")
    L.append("ส่งไฟล์ .txt และ .json นี้กลับมา (ไม่ต้องส่งภาพหน้าจอหรือบัญชี) แล้วทำตาม docs/box-runbook.md")
    L.append("")
    for d in devs:
        why = "; ".join(d["reasons"]) if d["reasons"] else "all checks passed"
        L.append(f"VERDICT {d['serial']}: {d['verdict']} - {why}")
    return "\n".join(L) + "\n"


def write_outputs(res: dict, out_dir: Path, when: datetime) -> tuple:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = when.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    js, tx = out_dir / f"box-probe-{stamp}.json", out_dir / f"box-probe-{stamp}.txt"
    js.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tx.write_text(render_text(res), encoding="utf-8")
    return js, tx


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------
def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="box_probe", description="Read-only probe of a box of phones.")
    ap.add_argument("--adb", default=os.environ.get("ADB") or "adb", help="path to adb (default: adb on PATH, or %%ADB%%)")
    ap.add_argument("--serial", nargs="+", action="extend", default=[], help="only these serials")
    ap.add_argument("--limit", type=int, default=None, help="probe at most N ready devices (default all)")
    ap.add_argument("--parallel", type=int, default=None, help="devices captured at once (default min(4, count))")
    ap.add_argument("--shots", type=int, default=5, help="sequential screencaps per device (default 5)")
    ap.add_argument("--raw-shots", type=int, default=2, dest="raw_shots",
                    help="raw (uncompressed) screencaps per device to compare speed (default 2, 0 = skip)")
    ap.add_argument("--out", default="runtime/probe", help="output folder (default runtime/probe)")
    ns = ap.parse_args(argv)
    if ns.shots < 1 or (ns.limit is not None and ns.limit < 0) or (ns.parallel is not None and ns.parallel < 0):
        ap.error("--shots must be >= 1; --limit and --parallel must be >= 0")
    return ns


def main(argv=None, runner: Runner | None = None, timer: Callable[[], float] | None = None,
         now: Callable[[], datetime] | None = None) -> int:
    import time
    ns = parse_args(argv)
    runner = runner or default_runner
    timer = timer or time.perf_counter
    now = now or (lambda: datetime.now(timezone.utc))
    when = now()
    try:
        res = run_probe(ns.adb, runner, timer, serials=ns.serial, limit=ns.limit, parallel=ns.parallel,
                        shots=ns.shots, now=lambda: when, log=lambda s: print(s, flush=True),
                        raw_shots=ns.raw_shots)
    except AdbNotFound:
        print("ERROR: adb could not be started. Install platform-tools or pass --adb <path to adb>.")
        return 2
    except ProbeError as e:
        print(f"ERROR: {e}")
        return 2
    js, tx = write_outputs(res, Path(ns.out), when)
    devs = res["devices"]
    print("verdicts: " + ", ".join(f"{d['serial']}={d['verdict']}" for d in devs) if devs else "no devices listed")
    print(f"wrote {redact(str(js))}")
    print(f"wrote {redact(str(tx))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
