"""Diagnostics CLI (docs/logging.md):

  python -m bot.diag bundle  [--log-dir DIR] [--out FILE.zip] [--max-kb N] [--with-captures]
  python -m bot.diag analyze [--log-dir DIR] [--run RUN_ID]

`bundle` packs the files a person can send when something goes wrong (tail of bot.log, events,
alerts, status, run summary, an index of the captures, the environment). It copies only an
allow-list of files, never config/*.local.yaml or accounts, and writes the user's home directory as
"~". `analyze` prints a plain-text report of the last run from events.jsonl / run-summary.json.
Exit codes: 0 ok, 1 nothing found. This module imports no cv2/numpy at load time.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAX_KB = 512
MAX_CAPTURES = 20          # newest PNGs added with --with-captures
SMALL_FILE_CAP = 256 * 1024
INDEX_LIMIT = 500

# analyze thresholds (see docs/logging.md)
SUS_ADB_RETRY = 5
SUS_LOOP_MAX_MS = 5000
SUS_UNKNOWN_DWELL_S = 60
SUS_LOW_RAM_MB = 600
SUS_HEARTBEAT_GAP = 3       # x heartbeat interval
SUS_FLAP_PER_MIN = 20
SUS_CAPTURES = 10

EXIT_NAMES = {0: "stopped", 1: "halt", 2: "driver failure", 3: "config error",
              -1: "crash (unexpected exception)", -2: "ended without a final status"}

try:
    _HOME = str(Path.home())
except Exception:  # pragma: no cover
    _HOME = ""
_USER_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]+Users[\\/]+|/mnt/[a-z]/Users/|/Users/|/home/)[^\\/\s'\"]+")


def redact(text: str) -> str:
    """The user's home directory (and any other /Users/<name>, /home/<name>, C:\\Users\\<name>) -> ~."""
    for home in sorted({h for h in (_HOME, _HOME.replace("\\", "/")) if len(h) > 1},
                       key=len, reverse=True):
        text = text.replace(home, "~")
    return _USER_PATH.sub("~", text)


def default_out(now: datetime) -> Path:
    return REPO_ROOT / "runtime" / "diag" / f"diag-{now.strftime('%Y%m%dT%H%M%SZ')}.zip"


def _resolve(p: str | Path) -> Path:
    path = Path(p)
    return path if path.is_absolute() else REPO_ROOT / path


# ---- bundle ---------------------------------------------------------------------------------------

def _tail_bytes(path: Path, limit: int) -> bytes | None:
    """The last `limit` bytes of a file, starting at a line boundary; None when unreadable."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - limit)
            f.seek(start)
            data = f.read()
    except OSError:
        return None
    if start > 0:
        nl = data.find(b"\n")
        data = data[nl + 1:] if nl >= 0 else b""
    return data


def _run_text(run, argv: list, timeout: float = 5.0) -> str | None:
    try:
        r = run(argv, capture_output=True, text=True, timeout=timeout, check=False,
                stdin=subprocess.DEVNULL, cwd=str(REPO_ROOT))
        out = (r.stdout or "").strip()
        return out if r.returncode == 0 and out else None
    except Exception:
        return None


def _env_text(run, now: datetime) -> str:
    def version(mod: str) -> str:
        try:
            m = __import__(mod)
            return str(getattr(m, "__version__", "?"))
        except Exception:
            return "not installed"

    adb = _run_text(run, ["adb", "version"])
    commit = _run_text(run, ["git", "rev-parse", "--short", "HEAD"])
    lines = [f"timestamp: {now.strftime('%Y-%m-%dT%H:%M:%SZ')}",
             f"os: {platform.platform()}",
             f"python: {platform.python_version()} ({platform.python_implementation()})",
             f"numpy: {version('numpy')}",
             f"opencv: {version('cv2')}",
             f"commit: {commit or 'unknown'}"]
    if adb:
        lines.append("adb: " + " | ".join(adb.splitlines()[:3]))
    else:
        lines.append("adb: not found (or `adb version` failed)")
    return redact("\n".join(lines)) + "\n"


README = """Yulgang W bot - diagnostics bundle
===================================
Made by `python -m bot.diag bundle`. Everything here is text except the optional PNGs.
The user's home directory is written as "~". Nothing from config/*.local.yaml, no accounts and
no passwords are collected. Do not commit this file to git; send it only to the person helping.

  bot.log             last part of the normal log (see the size limit in env of the command)
  events.jsonl        structured run events, one JSON object per line (docs/logging.md)
  events.jsonl.1      the newest rotated events file (only if it fitted)
  alerts.log          alerts the bot raised (halt, disconnected, stalled, ...)
  status.json         the bot's last status snapshot
  run-summary.json    totals of the run: seconds per state, counters, driver stats, exit code
  captures-index.txt  names and sizes of the screenshots the bot saved (the images are NOT
                      included unless --with-captures was used: they come from the game screen)
  captures/*.png      only with --with-captures: the newest few screenshots
  env.txt             OS, python/numpy/opencv versions, adb version, git commit, time
  README.txt          this file

Read it yourself with:  python -m bot.diag analyze --log-dir <the logs folder>
"""


def build_bundle(log_dir: Path, out: Path, max_kb: int, with_captures: bool,
                 capture_dir: Path, run, now: datetime) -> list[str] | None:
    """Write the zip; returns the list of entry names, or None when there was nothing to collect."""
    budget = max(1, int(max_kb)) * 1024
    entries: list[tuple[str, bytes]] = []
    found = False

    def add_text(name: str, data: bytes | None) -> bool:
        if data is None:
            return False
        entries.append((name, redact(data.decode("utf-8", "replace")).encode("utf-8")))
        return True

    found |= add_text("bot.log", _tail_bytes(log_dir / "bot.log", budget))
    ev = _tail_bytes(log_dir / "events.jsonl", 2 * budget)
    if add_text("events.jsonl", ev):
        found = True
        room = 2 * budget - len(ev)
        rotated = log_dir / "events.jsonl.1"
        try:
            if rotated.is_file() and rotated.stat().st_size <= room:
                add_text("events.jsonl.1", rotated.read_bytes())
        except OSError:
            pass
    for name in ("alerts.log", "status.json", "run-summary.json"):
        found |= add_text(name, _tail_bytes(log_dir / name, SMALL_FILE_CAP))
    if not found:
        return None

    pngs = []
    try:
        for p in capture_dir.iterdir():
            if p.suffix.lower() == ".png" and p.is_file() and not p.is_symlink():
                pngs.append((p.stat().st_mtime, p))
    except OSError:
        pass
    pngs.sort(key=lambda t: (t[0], t[1].name), reverse=True)
    index = [f"{p.name}\t{p.stat().st_size} bytes" for _, p in sorted(pngs, key=lambda t: t[1].name)
             [:INDEX_LIMIT]]
    header = f"{len(pngs)} PNG file(s) in the capture folder (names and sizes only)\n"
    entries.append(("captures-index.txt", (redact(header + "\n".join(index)) + "\n").encode()))
    if with_captures:
        for _, p in pngs[:MAX_CAPTURES]:
            try:
                entries.append((f"captures/{p.name}", p.read_bytes()))
            except OSError:
                pass
    entries.append(("env.txt", _env_text(run, now).encode("utf-8")))
    entries.append(("README.txt", README.encode("utf-8")))

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    stamp = now.timetuple()[:6]
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            zi = zipfile.ZipInfo(name, date_time=stamp)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    os.replace(tmp, out)
    return [n for n, _ in entries]


# ---- analyze ---------------------------------------------------------------------------------------

def _event_files(log_dir: Path) -> list[Path]:
    rotated = []
    try:
        for p in log_dir.glob("events.jsonl.*"):
            suffix = p.name.rsplit(".", 1)[-1]
            if suffix.isdigit():
                rotated.append((int(suffix), p))
    except OSError:
        return []
    out = [p for _, p in sorted(rotated, reverse=True)]  # .5 (oldest) ... .1, then the live file
    live = log_dir / "events.jsonl"
    if live.is_file():
        out.append(live)
    return out


def load_events(log_dir: Path) -> list[dict]:
    out = []
    for p in _event_files(log_dir):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue                    # a cut or damaged line
            if isinstance(d, dict) and isinstance(d.get("kind"), str):
                out.append(d)
    return out


def _load_summary(log_dir: Path) -> dict | None:
    try:
        d = json.loads((log_dir / "run-summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _fmt_dur(sec) -> str:
    try:
        s = int(round(float(sec)))
    except (TypeError, ValueError):
        return "?"
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s" if m else f"{s}s"


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _states_from_events(evs: list[dict], end_mono: float | None) -> tuple[dict, int, Counter]:
    seconds: dict[str, float] = {}
    changes, trans = 0, Counter()
    last = None
    for e in evs:
        if e["kind"] != "state":
            continue
        changes += 1
        src, dst, dw = e.get("from"), e.get("to"), _num(e.get("dwell_s"))
        if src and dw is not None:
            seconds[src] = seconds.get(src, 0.0) + dw
        if src and dst:
            trans[(src, dst)] += 1
        last = e
    if last is not None and end_mono is not None and _num(last.get("mono")) is not None:
        seconds[last.get("to")] = seconds.get(last.get("to"), 0.0) + max(0.0, end_mono - last["mono"])
    return seconds, changes, trans


def analyze_report(log_dir: Path, run_id: str | None = None) -> str | None:
    evs_all = load_events(log_dir)
    summary = _load_summary(log_dir)
    if not evs_all and not summary:
        return None
    lines: list[str] = []
    sus: list[str] = []
    P = lines.append

    if not evs_all:                          # only a summary file
        P(f"Run: {summary.get('run_id', '?')}  (events.jsonl not found; summary only)")
        P(f"Duration: {_fmt_dur(summary.get('duration_s'))}")
        code = summary.get("exit_code")
        P(f"Exit code: {code if code is not None else 'none (still running?)'}"
          + (f" ({EXIT_NAMES[code]})" if code in EXIT_NAMES else ""))
        if summary.get("halt_reason"):
            P(f"Halt reason: {summary['halt_reason']}")
        _table(P, summary.get("seconds_per_state") or {})
        P(f"State changes: {summary.get('state_changes', '?')}")
        P(f"Heartbeats: {summary.get('heartbeats', '?')}")
        P("Suspicious: not checked (no events)")
        return redact("\n".join(lines)) + "\n"

    rid = run_id or evs_all[-1].get("run")
    evs = [e for e in evs_all if e.get("run") == rid]
    if not evs:
        return None
    start = next((e for e in evs if e["kind"] == "run_start"), None)
    end = next((e for e in reversed(evs) if e["kind"] == "run_end"), None)
    last_mono = max((m for m in (_num(e.get("mono")) for e in evs) if m is not None), default=0.0)
    end_mono = _num(end.get("mono")) if end else last_mono
    same = summary if summary and summary.get("run_id") == rid else None

    P(f"Run: {rid}")
    if start:
        cfg = start.get("config") if isinstance(start.get("config"), dict) else {}
        P(f"Started: {start.get('t')}   mode: {start.get('mode')}   commit: {start.get('commit')}"
          f"   python: {start.get('python')}   opencv: {start.get('opencv')}")
        interval = _num(cfg.get("heartbeat_interval_s")) or 60.0
    else:
        P("Started: (run_start not in the files read: rotated away?)")
        interval = 60.0
    if end:
        code = end.get("exit_code")
        P(f"Ended: {end.get('t')}   Duration: {_fmt_dur(end.get('run_s'))}")
        P(f"Exit code: {code}" + (f" ({EXIT_NAMES[code]})" if code in EXIT_NAMES else ""))
        if end.get("reason"):
            P(f"Reason: {end['reason']}")
        if code not in (0, None):
            sus.append(f"the run ended with exit code {code}")
    else:
        P(f"Ended: no run_end event (still running, or the process was killed). "
          f"Last event at {_fmt_dur(last_mono)} into the run")
        sus.append("no run_end event: the bot may still be running, or was killed/crashed")
    halts = [e for e in evs if e["kind"] == "halt"]
    for h in halts:
        P(f"Halt: {h.get('reason')} (state {h.get('state')})")

    # states
    secs, changes, trans = _states_from_events(evs, end_mono)
    if same and isinstance(same.get("seconds_per_state"), dict):
        secs = {k: v for k, v in same["seconds_per_state"].items() if _num(v) is not None}
    _table(P, secs)
    P(f"State changes: {changes}")
    for (a, b), n in trans.most_common(5):
        P(f"  {a} -> {b}  x{n}")
    total = sum(secs.values()) or 0.0
    longest = max(((e.get("dwell_s"), e) for e in evs if e["kind"] == "state"
                   and e.get("from") == "UNKNOWN" and _num(e.get("dwell_s")) is not None),
                  key=lambda t: t[0], default=None)
    if longest and longest[0] > SUS_UNKNOWN_DWELL_S:
        sus.append(f"UNKNOWN screen for {longest[0]:.0f} s in one stretch")
    elif total and secs.get("UNKNOWN", 0) / total > 0.2:
        sus.append(f"UNKNOWN is {100 * secs['UNKNOWN'] / total:.0f}% of the run")
    if end_mono and end_mono > 120 and changes / (end_mono / 60) > SUS_FLAP_PER_MIN:
        sus.append(f"{changes / (end_mono / 60):.0f} state changes per minute (flapping)")

    # driver
    retries = [e for e in evs if e["kind"] == "adb_retry"]
    steps = Counter(e.get("step") for e in retries)
    cnt = Counter(e["kind"] for e in evs)
    P("Driver:")
    P(f"  adb_retry: {len(retries)}" + (" (" + ", ".join(f"{k} {v}" for k, v in steps.items()) + ")"
                                       if retries else ""))
    P(f"  adb_failure: {cnt['adb_failure']}")
    P(f"  screencap_salvaged: {cnt['screencap_salvaged']}")
    P(f"  screencap_retry: {cnt['screencap_retry']}")
    if len(retries) >= SUS_ADB_RETRY:
        sus.append(f"{len(retries)} adb_retry events (the driver recovered from many errors)")
    if steps.get("restart_server") or steps.get("reboot"):
        sus.append("the adb recovery ladder reached restart_server/reboot")
    if cnt["adb_failure"]:
        sus.append(f"{cnt['adb_failure']} adb_failure event(s) (a command failed for good)")
    if cnt["screencap_salvaged"]:
        sus.append(f"{cnt['screencap_salvaged']} screencap(s) salvaged from a non-zero exit")

    # heartbeats
    hbs = [e for e in evs if e["kind"] == "heartbeat"]
    P(f"Heartbeats: {len(hbs)} (interval {interval:g} s)")
    if hbs:
        avgs = [_num(h.get("loop_ms_avg")) for h in hbs if _num(h.get("loop_ms_avg")) is not None]
        maxs = [_num(h.get("loop_ms_max")) for h in hbs if _num(h.get("loop_ms_max")) is not None]
        if avgs:
            P(f"  loop ms (avg per heartbeat): first {avgs[0]:g} / last {avgs[-1]:g} / "
              f"max {max(maxs) if maxs else max(avgs):g}")
        sa = [_num(h.get("screencap_ms_avg")) for h in hbs if _num(h.get("screencap_ms_avg")) is not None]
        sm = [_num(h.get("screencap_ms_max")) for h in hbs if _num(h.get("screencap_ms_max")) is not None]
        if sa:
            P(f"  screencap ms (avg per heartbeat): first {sa[0]:g} / last {sa[-1]:g} / "
              f"max {max(sm) if sm else max(sa):g}")
        ram = [_num(h.get("free_ram_mb")) for h in hbs if _num(h.get("free_ram_mb")) is not None]
        if ram:
            P(f"  free RAM MB: first {ram[0]:g} / last {ram[-1]:g} / min {min(ram):g}")
            if min(ram) < SUS_LOW_RAM_MB:
                sus.append(f"free RAM dropped to {min(ram):g} MB")
        if maxs and max(maxs) > SUS_LOOP_MAX_MS:
            n = sum(1 for m in maxs if m > SUS_LOOP_MAX_MS)
            sus.append(f"loop latency spike: {max(maxs):g} ms ({n} heartbeat(s) above {SUS_LOOP_MAX_MS} ms)")
        monos = [m for m in (_num(h.get("mono")) for h in hbs) if m is not None]
        if end_mono is not None:
            monos.append(end_mono)
        gap_from = ([0.0] if start else []) + monos[:-1]
        worst = max((b - a for a, b in zip(gap_from, monos)), default=0.0)
        if worst > SUS_HEARTBEAT_GAP * interval:
            sus.append(f"heartbeat gap of {worst:.0f} s (expected every {interval:g} s): the loop stalled?")
    elif end_mono and end_mono > SUS_HEARTBEAT_GAP * interval:
        sus.append("no heartbeat events although the run was long enough for them")

    caps = cnt["capture"]
    P(f"Captures: {caps}")
    if caps >= SUS_CAPTURES:
        sus.append(f"{caps} captures (many unknown screens?)")

    alerts = [e for e in evs if e["kind"] == "alert"]
    P(f"Alerts: {len(alerts)}")
    for a in alerts[:20]:
        P(f"  {str(a.get('t', ''))[11:19]} {a.get('alert')}: {a.get('text')}")
    if len(alerts) > 20:
        P(f"  ... {len(alerts) - 20} more")

    P("Suspicious: none" if not sus else "Suspicious:")
    for s in sus:
        P(f"  - {s}")
    return redact("\n".join(lines)) + "\n"


def _table(P, secs: dict) -> None:
    P("Time per state:")
    total = sum(v for v in secs.values() if _num(v) is not None) or 0.0
    if not secs:
        P("  (no data)")
        return
    P(f"  {'state':<22}{'seconds':>10}  share")
    for k, v in sorted(secs.items(), key=lambda kv: -kv[1]):
        share = f"{100 * v / total:5.1f}%" if total else "   -"
        P(f"  {k:<22}{v:>10.0f}  {share}")


# ---- CLI ---------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None, now: datetime | None = None,
         run: Callable = subprocess.run) -> int:
    ap = argparse.ArgumentParser(prog="python -m bot.diag")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bundle", help="write a zip a person can send when something goes wrong")
    b.add_argument("--log-dir", default="logs")
    b.add_argument("--out", default=None)
    b.add_argument("--max-kb", type=int, default=DEFAULT_MAX_KB)
    b.add_argument("--with-captures", action="store_true")
    b.add_argument("--capture-dir", default=None,
                   help="default: the 'captures' folder next to the log folder")
    a = sub.add_parser("analyze", help="print a report of the last run")
    a.add_argument("--log-dir", default="logs")
    a.add_argument("--run", default=None, help="a run id (default: the last run in the files)")
    args = ap.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    log_dir = _resolve(args.log_dir)

    if args.cmd == "analyze":
        report = analyze_report(log_dir, args.run)
        if report is None:
            print("No run data found (events.jsonl / run-summary.json) in the log folder.")
            return 1
        sys.stdout.write(report)
        return 0

    out = _resolve(args.out) if args.out else default_out(now)
    cap = _resolve(args.capture_dir) if args.capture_dir else log_dir.parent / "captures"
    names = build_bundle(log_dir, out, args.max_kb, args.with_captures, cap, run, now)
    if names is None:
        print("Nothing to collect: no log files found in the log folder.", file=sys.stderr)
        return 1
    print(f"wrote {out.name} ({out.stat().st_size} bytes): {', '.join(names)}")
    print("Send it only to the person helping you. Do not commit it to git.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
