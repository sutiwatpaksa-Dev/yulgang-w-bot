"""Pure, read-only file helpers of the panel (logs, status.json, alerts.log, captures)."""
from __future__ import annotations

import json
import re
from pathlib import Path

_ALERT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:[,.]\d+)?\s+(\S.*)$")
ALERT_TAIL_LINES = 50


def tail_lines(path, n: int, max_bytes: int = 65536) -> list:
    """Last `n` lines of a text file, reading at most `max_bytes` from its end."""
    if n <= 0:
        return []
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - max_bytes)
            f.seek(start)
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    if start > 0 and lines:
        lines = lines[1:]  # the first line is probably cut in the middle
    return lines[-n:]


def read_status(path) -> dict | None:
    """status.json as a dict; None when missing, partial or not an object."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


SUMMARY_NUM = ("duration_s", "exit_code", "state_changes", "captures", "heartbeats")
SUMMARY_STR = ("run_id", "started_at", "ended_at", "updated_at", "last_state", "halt_reason")


def read_summary(path) -> dict | None:
    """The few fields of run-summary.json the panel shows; None when the file is missing, partial,
    not an object or has none of them. Wrongly typed values are dropped, text is cut."""
    data = read_status(path)
    if data is None:
        return None
    out: dict = {}
    for k in SUMMARY_NUM:
        v = data.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = v
        elif k == "exit_code" and k in data and v is None:
            out[k] = None
    for k in SUMMARY_STR:
        v = data.get(k)
        if isinstance(v, str):
            out[k] = v[:200]
        elif k in ("ended_at", "halt_reason") and k in data and v is None:
            out[k] = None
    return out if any(v is not None for v in out.values()) else None


def parse_alert_line(line: str) -> dict | None:
    """'<date> <time> <kind> | <text> [| <detail>]' (bot) or '<date>T<time> fleet <kind> | <text>'."""
    m = _ALERT_RE.match(line.strip())
    if not m:
        return None
    parts = [p.strip() for p in m.group(3).split(" | ", 2)]
    if len(parts) < 2 or not parts[0]:
        return None
    return {"at": f"{m.group(1)} {m.group(2)}", "kind": parts[0].split()[-1], "text": parts[1],
            "detail": parts[2] if len(parts) > 2 else ""}


def merged_alerts(sources, n: int) -> list:
    """The newest `n` alerts over several (label, path) logs, newest first, each with its source."""
    out = []
    for label, path in sources:
        for line in tail_lines(path, ALERT_TAIL_LINES):
            a = parse_alert_line(line)
            if a is not None:
                a["source"] = label
                out.append(a)
    out.sort(key=lambda a: a["at"], reverse=True)
    return out[:max(0, n)]


def latest_capture(directory) -> Path | None:
    """Newest *.png directly inside `directory` (no sub-folders, no links); None when there is none."""
    best, best_t = None, -1.0
    try:
        for p in Path(directory).iterdir():
            if p.suffix.lower() != ".png" or p.is_symlink() or not p.is_file():
                continue
            t = p.stat().st_mtime
            if t > best_t:
                best, best_t = p, t
    except OSError:
        return None
    return best
