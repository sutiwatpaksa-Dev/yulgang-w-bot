"""bot.control.procscan: recognising bot processes from /proc cmdlines, and AdoptedProc."""
import json
import signal

from bot.control.procscan import AdoptedProc, BotProc, parse_bot_procs, scan_proc

PY = "/opt/ygvenv/bin/python"


def test_parse_recognises_kinds():
    entries = [
        (10, [PY, "-m", "bot", "--config", "runtime/fleet/2/bot.yaml", "--log-dir", "x"]),
        (11, [PY, "-m", "bot", "--config", "config/bot.wsl.local.yaml"]),
        (12, [PY, "-m", "bot.fleet", "run"]),
        (13, [PY, "-m", "bot.control", "serve"]),  # the panel itself: not a bot
        (14, ["grep", "-m", "bot", "x"]),  # not python
        (15, ["bash"]),
        (16, [PY, "-m", "bot", "--config=runtime/fleet/0/bot.yaml"]),
        (17, [PY, "-m", "bot"]),  # no --config: default config = foreign
        (18, [PY, "-m", "bot.fleet", "status"]),  # a read-only fleet command is not a runner
        (19, ["env", "PYTHONPATH=.", PY, "-m", "bot", "--config", "/abs/x/runtime/fleet/7/bot.yaml"]),
    ]
    got = {p.pid: p for p in parse_bot_procs(entries)}
    assert got[10] == BotProc(10, "control", 2)
    assert got[11] == BotProc(11, "foreign", None)
    assert got[12] == BotProc(12, "fleet_cli", None)
    assert got[16] == BotProc(16, "control", 0)
    assert got[17] == BotProc(17, "foreign", None)
    assert got[19] == BotProc(19, "control", 7)
    assert set(got) == {10, 11, 12, 16, 17, 19}


def test_parse_ignores_odd_index_text():
    got = parse_bot_procs([(1, [PY, "-m", "bot", "--config", "runtime/fleet/x/bot.yaml"]),
                           (2, [PY, "-m", "bot", "--config", "runtime/fleet/2/../bot.yaml"])])
    assert [p.kind for p in got] == ["foreign", "foreign"]


def test_scan_proc_reads_fake_proc_tree(tmp_path):
    for pid, argv in ((5, [PY, "-m", "bot", "--config", "runtime/fleet/3/bot.yaml"]),
                      (6, ["sleep", "1"])):
        d = tmp_path / str(pid)
        d.mkdir()
        (d / "cmdline").write_bytes("\0".join(argv).encode() + b"\0")
    (tmp_path / "self").mkdir()
    (tmp_path / "99").mkdir()  # no cmdline (process vanished)
    assert scan_proc(str(tmp_path)) == [BotProc(5, "control", 3)]
    assert scan_proc(str(tmp_path / "missing")) == []


def test_adopted_poll_and_exit_code_from_status(tmp_path):
    st = tmp_path / "status.json"
    alive = {"v": True}
    p = AdoptedProc(42, st, alive=lambda pid: alive["v"])
    assert p.poll() is None
    st.write_text(json.dumps({"exit": None}), encoding="utf-8")
    assert p.poll() is None
    alive["v"] = False
    st.write_text(json.dumps({"exit": 1}), encoding="utf-8")
    assert p.poll() == 1
    assert p.poll() == 1  # stays


def test_adopted_gone_without_exit_is_stopped(tmp_path):
    p = AdoptedProc(42, tmp_path / "missing.json", alive=lambda pid: False)
    assert p.poll() == 0


def test_adopted_kill_sends_sigkill(tmp_path):
    calls = []
    p = AdoptedProc(42, tmp_path / "s.json", alive=lambda pid: True,
                    kill=lambda pid, sig: calls.append((pid, sig)))
    p.kill()
    assert calls == [(42, signal.SIGKILL)]
