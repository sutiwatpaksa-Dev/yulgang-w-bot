"""bot.diag: the diagnostics bundle and the analyze report."""
import json
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from bot import diag

NOW = datetime(2026, 12, 3, 10, 15, 30, tzinfo=timezone.utc)
HOME = str(Path.home())


def fake_run(argv, **kw):
    if argv[:2] == ["adb", "version"]:
        return subprocess.CompletedProcess(argv, 0, stdout="Android Debug Bridge version 1.0.41\nVersion 34\nInstalled as C:\\Users\\someone\\adb.exe\n", stderr="")
    raise FileNotFoundError(argv[0])


@pytest.fixture
def logs(tmp_path):
    d = tmp_path / "logs"
    d.mkdir()
    (d / "bot.log").write_text(
        "".join(f"2026-12-03 10:00:{i % 60:02d} INFO line {i} {HOME}/secret/{i}\n" for i in range(4000)),
        encoding="utf-8")
    (d / "events.jsonl").write_text('{"kind":"run_start"}\n', encoding="utf-8")
    (d / "events.jsonl.1").write_text('{"kind":"old"}\n', encoding="utf-8")
    (d / "alerts.log").write_text("2026-12-03 10:00:00,000 halt | The bot halted\n", encoding="utf-8")
    (d / "status.json").write_text(json.dumps({"state": "FARMING"}), encoding="utf-8")
    (d / "run-summary.json").write_text(json.dumps({"run_id": "R"}), encoding="utf-8")
    (d / "bot.local.yaml").write_text("password: hunter2\n", encoding="utf-8")   # never collected
    (d / "accounts.txt").write_text("user: bob\n", encoding="utf-8")
    cap = tmp_path / "captures"
    cap.mkdir()
    for i in range(3):
        (cap / f"2026120{i}_unknown.png").write_bytes(b"\x89PNG" + b"0" * 100)
    (cap / "notes.txt").write_text("x")
    return d


def bundle(logs, tmp_path, *extra, name="out.zip"):
    out = tmp_path / name
    code = diag.main(["bundle", "--log-dir", str(logs), "--out", str(out), *extra],
                     now=NOW, run=fake_run)
    return code, out


def read(out):
    with zipfile.ZipFile(out) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_bundle_has_the_expected_files_and_only_those(logs, tmp_path):
    code, out = bundle(logs, tmp_path)
    assert code == 0
    names = set(read(out))
    assert names == {"bot.log", "events.jsonl", "events.jsonl.1", "alerts.log", "status.json",
                     "run-summary.json", "captures-index.txt", "env.txt", "README.txt"}


def test_never_includes_local_config_or_account_files(logs, tmp_path):
    _, out = bundle(logs, tmp_path)
    blob = b"".join(read(out).values())
    assert b"hunter2" not in blob and b"bob" not in blob


def test_bot_log_is_the_tail_cut_on_a_line_boundary(logs, tmp_path):
    _, out = bundle(logs, tmp_path, "--max-kb", "8")
    text = read(out)["bot.log"].decode("utf-8")
    assert 6 * 1024 < len(text.encode()) <= 8 * 1024
    assert "line 3999" in text and "line 0 " not in text
    assert text.splitlines()[0].startswith("2026-12-03")


def test_home_directory_is_redacted_in_text_files(logs, tmp_path):
    (logs / "alerts.log").write_text(f"x {HOME}/a and C:\\Users\\someone\\b and /mnt/c/Users/someone/c\n",
                                     encoding="utf-8")
    _, out = bundle(logs, tmp_path)
    files = read(out)
    blob = b"".join(files.values()).decode("utf-8", "replace")
    assert HOME not in blob and "someone" not in blob
    assert "~" in files["alerts.log"].decode()


def test_captures_are_indexed_by_name_and_size_but_not_included_by_default(logs, tmp_path):
    _, out = bundle(logs, tmp_path)
    files = read(out)
    idx = files["captures-index.txt"].decode()
    assert "20261201_unknown.png" in idx and "notes.txt" not in idx and "104" in idx
    assert not any(n.lower().endswith(".png") or n.startswith("captures/") for n in files)


def test_with_captures_adds_the_pngs(logs, tmp_path):
    _, out = bundle(logs, tmp_path, "--with-captures")
    pngs = [n for n in read(out) if n.endswith(".png")]
    assert len(pngs) == 3 and all(n.startswith("captures/") for n in pngs)


def test_with_captures_is_limited_to_the_newest_ones(logs, tmp_path):
    cap = logs.parent / "captures"
    for i in range(40):
        (cap / f"x{i:02d}.png").write_bytes(b"\x89PNG")
    _, out = bundle(logs, tmp_path, "--with-captures")
    assert len([n for n in read(out) if n.endswith(".png")]) == diag.MAX_CAPTURES


def test_explicit_capture_dir(logs, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "z.png").write_bytes(b"\x89PNG")
    out = tmp_path / "o.zip"
    diag.main(["bundle", "--log-dir", str(logs), "--out", str(out), "--capture-dir", str(other)],
              now=NOW, run=fake_run)
    assert "z.png" in read(out)["captures-index.txt"].decode()


def test_rotated_events_are_left_out_when_there_is_no_room(logs, tmp_path):
    (logs / "events.jsonl").write_text(("e" * 99 + "\n") * 30, encoding="utf-8")
    (logs / "events.jsonl.1").write_text(("o" * 99 + "\n") * 30, encoding="utf-8")
    _, out = bundle(logs, tmp_path, "--max-kb", "1")      # events budget = 2 KB
    files = read(out)
    assert "events.jsonl" in files and "events.jsonl.1" not in files
    assert len(files["events.jsonl"]) <= 2048


def test_env_txt_contents(logs, tmp_path):
    _, out = bundle(logs, tmp_path)
    env = read(out)["env.txt"].decode()
    assert "2026-12-03T10:15:30Z" in env and "python" in env.lower()
    assert "numpy" in env and "opencv" in env and "commit" in env.lower()
    assert "Android Debug Bridge version 1.0.41" in env
    assert "someone" not in env


def test_env_txt_when_adb_is_missing(logs, tmp_path):
    out = tmp_path / "o.zip"
    diag.main(["bundle", "--log-dir", str(logs), "--out", str(out)], now=NOW,
              run=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("adb")))
    assert "adb: not found" in read(out)["env.txt"].decode()


def test_readme_explains_the_contents(logs, tmp_path):
    _, out = bundle(logs, tmp_path)
    readme = read(out)["README.txt"].decode()
    for word in ("bot.log", "events.jsonl", "run-summary.json", "captures-index.txt", "env.txt"):
        assert word in readme


def test_missing_optional_files_are_fine_and_nothing_found_exits_1(tmp_path):
    d = tmp_path / "logs"
    d.mkdir()
    (d / "bot.log").write_text("hello\n", encoding="utf-8")
    out = tmp_path / "o.zip"
    assert diag.main(["bundle", "--log-dir", str(d), "--out", str(out)], now=NOW, run=fake_run) == 0
    assert "bot.log" in read(out) and "events.jsonl" not in read(out)
    empty = tmp_path / "empty"
    out2 = tmp_path / "o2.zip"
    assert diag.main(["bundle", "--log-dir", str(empty), "--out", str(out2)], now=NOW, run=fake_run) == 1
    assert not out2.exists()


def test_default_output_location_and_name():
    p = diag.default_out(NOW)
    assert p.parent.name == "diag" and p.parent.parent.name == "runtime"
    assert p.name == "diag-20261203T101530Z.zip"


def test_default_output_is_git_ignored():
    root = Path(diag.__file__).resolve().parents[1]
    ign = (root / ".gitignore").read_text(encoding="utf-8").split()
    assert "runtime/" in ign and "diag-*.zip" in ign


def test_redact_helper():
    assert diag.redact(f"{HOME}/x") == "~/x"
    assert diag.redact("C:\\Users\\bob\\Desktop") == "~\\Desktop"
    assert diag.redact("/home/bob/x") == "~/x"
    assert diag.redact("nothing here") == "nothing here"


# ---- analyze -----------------------------------------------------------------------------------------

def ev(kind, mono, run="R1", **kw):
    return {"t": f"2026-12-03T10:00:{int(mono) % 60:02d}.000+07:00", "mono": mono, "run": run,
            "kind": kind, **kw}


def write_events(d, events, junk=False):
    lines = [json.dumps(e) for e in events]
    if junk:
        lines.insert(2, "{not json")
        lines.append('{"kind": "state", "tru')       # a cut last line
    (d / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def story():
    out = [ev("run_start", 0, mode="level", commit="abc1234", config={"heartbeat_interval_s": 60.0})]
    out.append(ev("state", 1, **{"from": None, "to": "FARMING"}, actions=[], dwell_s=None))
    for i in range(5):
        out.append(ev("state", 100 + i * 100, **{"from": "FARMING", "to": "DEAD"}, actions=[], dwell_s=99.0))
        out.append(ev("state", 110 + i * 100, **{"from": "DEAD", "to": "FARMING"}, actions=[], dwell_s=10.0))
    out.append(ev("state", 700, **{"from": "FARMING", "to": "UNKNOWN"}, actions=[], dwell_s=190.0))
    out.append(ev("state", 800, **{"from": "UNKNOWN", "to": "FARMING"}, actions=[], dwell_s=100.0))
    for i, step in enumerate(["plain", "retry", "plain", "retry", "restart_server"]):
        out.append(ev("adb_retry", 300 + i, step=step, cmd="shell input", error="device offline"))
    out.append(ev("screencap_salvaged", 310))
    out.append(ev("screencap_retry", 311, attempt=1, reason="x"))
    out.append(ev("heartbeat", 60, state="FARMING", frames=40, loop_ms_avg=120.0, loop_ms_max=300.0,
                  screencap_ms_avg=60.0, screencap_ms_max=90.0, driver={}, adb_errors=0, free_ram_mb=2000))
    out.append(ev("heartbeat", 120, state="FARMING", frames=40, loop_ms_avg=150.0, loop_ms_max=9000.0,
                  screencap_ms_avg=70.0, screencap_ms_max=95.0, driver={}, adb_errors=5, free_ram_mb=400))
    out.append(ev("heartbeat", 600, state="FARMING", frames=40, loop_ms_avg=180.0, loop_ms_max=400.0,
                  screencap_ms_avg=80.0, screencap_ms_max=99.0, driver={}, adb_errors=0, free_ram_mb=1900))
    out.append(ev("alert", 650, alert="stalled", text="EXP per minute is 0", n=620, state="FARMING"))
    out.append(ev("halt", 900, reason="death loop", state="DEAD", driver_failure=False))
    out.append(ev("run_end", 901, exit_code=1, reason="death loop", run_s=901.0, stats={"deaths": 5}))
    return out


def analyze(logs, *extra, capsys):
    code = diag.main(["analyze", "--log-dir", str(logs), *extra], now=NOW, run=fake_run)
    return code, capsys.readouterr().out


def test_analyze_reports_the_run_header(tmp_path, capsys):
    write_events(tmp_path, story())
    code, out = analyze(tmp_path, capsys=capsys)
    assert code == 0
    assert "R1" in out and "exit code: 1" in out.lower() and "death loop" in out
    assert "15m 01s" in out or "901" in out


def test_analyze_time_per_state_table_and_transitions(tmp_path, capsys):
    write_events(tmp_path, story())
    _, out = analyze(tmp_path, capsys=capsys)
    assert "Time per state" in out and "FARMING" in out and "DEAD" in out and "UNKNOWN" in out
    assert "State changes: 13" in out
    assert "FARMING -> DEAD" in out and "x5" in out


def test_analyze_prefers_the_summary_seconds_when_it_is_the_same_run(tmp_path, capsys):
    write_events(tmp_path, story())
    (tmp_path / "run-summary.json").write_text(json.dumps(
        {"run_id": "R1", "seconds_per_state": {"FARMING": 12345.0}}), encoding="utf-8")
    _, out = analyze(tmp_path, capsys=capsys)
    assert "12345" in out


def test_analyze_ignores_a_summary_of_another_run(tmp_path, capsys):
    write_events(tmp_path, story())
    (tmp_path / "run-summary.json").write_text(json.dumps(
        {"run_id": "OTHER", "seconds_per_state": {"FARMING": 12345.0}}), encoding="utf-8")
    _, out = analyze(tmp_path, capsys=capsys)
    assert "12345" not in out


def test_analyze_driver_section(tmp_path, capsys):
    write_events(tmp_path, story())
    _, out = analyze(tmp_path, capsys=capsys)
    assert "adb_retry: 5" in out and "plain 2" in out and "retry 2" in out
    assert "restart_server 1" in out
    assert "screencap_salvaged: 1" in out and "screencap_retry: 1" in out and "adb_failure: 0" in out


def test_analyze_heartbeat_trend_and_alerts(tmp_path, capsys):
    write_events(tmp_path, story())
    _, out = analyze(tmp_path, capsys=capsys)
    assert "Heartbeats: 3" in out
    assert "first 120" in out and "last 180" in out and "max 9000" in out
    assert "stalled" in out and "EXP per minute is 0" in out


def test_analyze_flags_suspicious_things(tmp_path, capsys):
    write_events(tmp_path, story())
    _, out = analyze(tmp_path, capsys=capsys)
    sus = out.split("Suspicious")[1]
    assert "adb_retry" in sus                       # 5 recoveries
    assert "UNKNOWN" in sus                         # 190 s in UNKNOWN
    assert "latency" in sus.lower()                 # 9000 ms spike
    assert "RAM" in sus                             # 400 MB free
    assert "heartbeat" in sus.lower()               # 120 -> 600 gap


def test_analyze_quiet_run_has_nothing_suspicious(tmp_path, capsys):
    ev_ = [ev("run_start", 0, config={"heartbeat_interval_s": 60.0}),
           ev("state", 1, **{"from": None, "to": "FARMING"}, actions=[], dwell_s=None),
           ev("heartbeat", 60, state="FARMING", frames=40, loop_ms_avg=100.0, loop_ms_max=200.0,
              screencap_ms_avg=50.0, screencap_ms_max=80.0, driver={}, adb_errors=0, free_ram_mb=3000),
           ev("run_end", 61, exit_code=0, reason=None, run_s=61.0, stats={})]
    write_events(tmp_path, ev_)
    code, out = analyze(tmp_path, capsys=capsys)
    assert code == 0 and "Suspicious: none" in out


def test_analyze_a_run_without_run_end(tmp_path, capsys):
    write_events(tmp_path, story()[:-2])
    _, out = analyze(tmp_path, capsys=capsys)
    assert "no run_end" in out.lower()


def test_analyze_tolerates_junk_and_cut_lines(tmp_path, capsys):
    write_events(tmp_path, story(), junk=True)
    code, out = analyze(tmp_path, capsys=capsys)
    assert code == 0 and "R1" in out


def test_analyze_reports_the_last_run_unless_asked(tmp_path, capsys):
    old = [ev("run_start", 0, run="OLD"), ev("run_end", 5, run="OLD", exit_code=0, reason=None,
                                             run_s=5.0, stats={})]
    write_events(tmp_path, old + story())
    _, out = analyze(tmp_path, capsys=capsys)
    assert "R1" in out and "OLD" not in out.split("Run:")[1].split("\n")[0]
    _, out2 = analyze(tmp_path, "--run", "OLD", capsys=capsys)
    assert "Run: OLD" in out2


def test_analyze_reads_rotated_files_too(tmp_path, capsys):
    s = story()
    (tmp_path / "events.jsonl.1").write_text("\n".join(json.dumps(e) for e in s[:5]) + "\n", encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("\n".join(json.dumps(e) for e in s[5:]) + "\n", encoding="utf-8")
    _, out = analyze(tmp_path, capsys=capsys)
    assert "mode" in out.lower() or "R1" in out
    assert "State changes: 13" in out


def test_analyze_nothing_found_exits_1(tmp_path, capsys):
    code, out = analyze(tmp_path / "nope", capsys=capsys)
    assert code == 1 and "no run data" in out.lower()
    (tmp_path / "events.jsonl").write_text("", encoding="utf-8")
    assert analyze(tmp_path, capsys=capsys)[0] == 1


def test_analyze_falls_back_to_the_summary_alone(tmp_path, capsys):
    (tmp_path / "run-summary.json").write_text(json.dumps(
        {"run_id": "S1", "duration_s": 50, "exit_code": 0, "seconds_per_state": {"FARMING": 50.0},
         "state_changes": 1, "heartbeats": 0}), encoding="utf-8")
    code, out = analyze(tmp_path, capsys=capsys)
    assert code == 0 and "S1" in out and "FARMING" in out


def test_analyze_output_is_redacted(tmp_path, capsys):
    e = story()
    e[0]["config"]["x"] = f"{HOME}/secret"
    e.append(ev("alert", 899, alert="halt", text=f"{HOME}/leak", n=0, state=""))
    write_events(tmp_path, e)
    _, out = analyze(tmp_path, capsys=capsys)
    assert HOME not in out
