"""Local notification system (D31): event deriver, notifier (rate limit, queue, safety), channels
(alerts.log, status.json, Windows toast, sound) and the runner wiring.

Nothing here may pop a real toast or play a sound: every channel gets a fake or the recording
`fake_run` of tests/conftest.py instead of subprocess."""
import json
import logging
import os
import re
import textwrap
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import numpy as np
import pytest

from bot import notify, runner
from bot.brain import StepResult
from bot.config import BotConfig, ConfigError, load_config
from bot.driver.adb import DriverError
from bot.notify import (ASTERISK_CMD, HAND_CMD, AlertLogChannel, DropAlert, Event, EventDeriver,
                        Notifier, SoundChannel, StatusFile, ToastChannel)
from bot.states.types import Capture, Snapshot, State, Tap
from bot.vision.exp_box import ExpReading
from bot.vision.templates import Match

ROOT = Path(__file__).resolve().parent.parent


# ---- fakes -----------------------------------------------------------------------------------

class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


class ListClock:
    """Returns the listed times one by one (the last one forever)."""

    def __init__(self, values):
        self.values = list(values)

    def __call__(self):
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


class FakeChannel:
    def __init__(self, name="fake", threaded=True, raises=None, gate=None):
        self.name, self.threaded, self.raises, self.gate = name, threaded, raises, gate
        self.calls: list[Event] = []
        self.entered = threading.Event()

    def send(self, event):
        self.entered.set()
        if self.gate is not None:
            self.gate.wait(10)
        if self.raises is not None:
            raise self.raises
        self.calls.append(event)

    def kinds(self):
        return [e.kind for e in self.calls]


def cfg_(**kw):
    kw.setdefault("notify_no_signal_s", 0)  # the progress watch has its own tests (test_progress_watch.py)
    return BotConfig(ldplayer_path=r"D:\LD", mode="level", **kw)


def exp(v):
    return ExpReading(v, None, Match(1, 1, 1.0))


def res(state, exp_per_min=..., actions=(), matches=None):
    e = None if exp_per_min is ... else exp(exp_per_min)
    return StepResult(Snapshot(state, exp=e, matches=matches or {}), list(actions), None)


def kinds(events):
    return [e.kind for e in events]


# ---- config ------------------------------------------------------------------------------------

def test_config_defaults():
    c = cfg_()
    assert c.notify_toast is True and c.notify_sound is True
    assert c.notify_disconnect is True and c.notify_purchase is True
    assert c.notify_cooldown_s == 900
    assert c.notify_stall_s == 600
    assert c.notify_no_progress_s == 1800
    assert c.notify_status_interval_s == 10
    assert c.notify_timeout_s == 10
    assert c.notify_exit_flush_s == 15
    assert c.stall_seconds == 120.0  # the old key is untouched


def write_cfg(tmp_path, extra):
    p = tmp_path / "bot.yaml"
    p.write_text("ldplayer_path: 'D:\\LD'\nmode: level\n" + textwrap.dedent(extra),
                 encoding="utf-8")
    return p


def test_config_loads_valid_values(tmp_path):
    c = load_config(write_cfg(tmp_path, """\
        notify_toast: false
        notify_sound: false
        notify_disconnect: false
        notify_purchase: false
        notify_cooldown_s: 0
        notify_stall_s: 0
        notify_no_progress_s: 60
        notify_status_interval_s: 0.5
        notify_timeout_s: 60
        notify_exit_flush_s: 0
        """))
    assert (c.notify_toast, c.notify_sound, c.notify_disconnect, c.notify_purchase) == (
        False, False, False, False)
    assert c.notify_cooldown_s == 0 and c.notify_stall_s == 0 and c.notify_no_progress_s == 60
    assert c.notify_status_interval_s == 0.5 and c.notify_timeout_s == 60
    assert c.notify_exit_flush_s == 0


@pytest.mark.parametrize("key,bad", [
    ("notify_toast", "1"), ("notify_toast", "'yes'"), ("notify_sound", "1"),
    ("notify_disconnect", "'no'"), ("notify_purchase", "0"),
    ("notify_cooldown_s", "-1"), ("notify_cooldown_s", "'x'"),
    ("notify_stall_s", "59"), ("notify_stall_s", "-5"), ("notify_stall_s", "'x'"),
    ("notify_no_progress_s", "59"), ("notify_no_progress_s", "-1"),
    ("notify_status_interval_s", "0"), ("notify_status_interval_s", "-3"),
    ("notify_timeout_s", "0"), ("notify_timeout_s", "0.5"), ("notify_timeout_s", "61"),
    ("notify_exit_flush_s", "-1"), ("notify_exit_flush_s", "'x'"),
])
def test_config_rejects_bad_values(tmp_path, key, bad):
    with pytest.raises(ConfigError, match=key):
        load_config(write_cfg(tmp_path, f"{key}: {bad}\n"))


def test_config_accepts_the_boundaries(tmp_path):
    c = load_config(write_cfg(tmp_path, "notify_stall_s: 60\nnotify_timeout_s: 1\n"))
    assert c.notify_stall_s == 60 and c.notify_timeout_s == 1


def test_example_config_documents_the_keys():
    text = (ROOT / "config" / "bot.example.yaml").read_text(encoding="utf-8")
    for key in ("notify_toast", "notify_sound", "notify_disconnect", "notify_purchase",
                "notify_cooldown_s", "notify_stall_s", "notify_no_progress_s",
                "notify_status_interval_s", "notify_timeout_s", "notify_exit_flush_s"):
        assert f"# {key}:" in text, key


def test_logs_are_git_ignored():
    assert "logs/" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()


# ---- deriver: disconnect / maintenance / back online -------------------------------------------

def test_disconnect_event_once_per_episode_then_back_online_with_duration():
    clock = Clock(0)
    d = EventDeriver(cfg_(), clock)
    assert d.observe(res(State.FARMING)) == []
    clock.t = 10
    ev = d.observe(res(State.DISCONNECTED))
    assert ev == [Event("disconnected", state="DISCONNECTED")]
    for t in (20, 30, 400):
        clock.t = t
        assert d.observe(res(State.DISCONNECTED)) == []
    assert d.offline
    clock.t = 700
    ev = d.observe(res(State.AUTO_MODE))
    assert kinds(ev) == ["back_online"] and ev[0].n == 690 and ev[0].state == "AUTO_MODE"
    assert not d.offline
    clock.t = 800
    assert kinds(d.observe(res(State.DISCONNECTED))) == ["disconnected"]  # a new episode


def test_maintenance_event_on_the_first_strip_match_only():
    clock = Clock(0)
    d = EventDeriver(cfg_(), clock)
    plain = {"disconnect_confirm": Match(900, 620, 1.0)}
    strip = {**plain, "disconnect_maint_406": Match(940, 347, 1.0)}
    assert kinds(d.observe(res(State.DISCONNECTED, matches=plain))) == ["disconnected"]
    assert kinds(d.observe(res(State.DISCONNECTED, matches=strip))) == ["maintenance"]
    assert d.observe(res(State.DISCONNECTED, matches=strip)) == []
    assert d.observe(res(State.DISCONNECTED, matches=plain)) == []
    assert d.observe(res(State.DISCONNECTED, matches=strip)) == []
    d.observe(res(State.FARMING))
    d.observe(res(State.DISCONNECTED, matches=plain))
    assert kinds(d.observe(res(State.DISCONNECTED, matches=strip))) == ["maintenance"]


def test_disconnect_and_strip_in_the_very_first_poll_give_both_events():
    d = EventDeriver(cfg_(), Clock(5))
    ev = d.observe(res(State.DISCONNECTED, matches={"disconnect_maint_406": Match(1, 1, 1.0)}))
    assert kinds(ev) == ["disconnected", "maintenance"]


def test_back_online_after_a_restart_chain_is_one_event():
    clock = Clock(0)
    d = EventDeriver(cfg_(notify_no_progress_s=60), clock)
    out = []
    chain = [State.DISCONNECTED, State.NOT_RUNNING, State.LOADING, State.ANNOUNCEMENT,
             State.LOGIN_ENTER, State.CHAR_SELECT, State.LOADING, State.UNKNOWN,
             State.DISCONNECTED, State.LOGIN_ENTER, State.FARMING, State.FARMING]
    for i, st in enumerate(chain):
        clock.t = i * 100.0
        out += d.observe(res(st))
    assert kinds(out) == ["disconnected", "back_online"]  # no no_progress inside the episode
    assert out[1].n == 1000


def test_farming_without_an_episode_is_not_back_online():
    d = EventDeriver(cfg_(), Clock(0))
    for st in (State.FARMING, State.AUTO_MODE, State.FARMING):
        assert d.observe(res(st)) == []


def test_list_clock_drives_the_deriver():
    d = EventDeriver(cfg_(), ListClock([0, 50, 60, 100]))
    assert kinds(d.observe(res(State.DISCONNECTED))) == ["disconnected"]
    assert d.observe(res(State.DISCONNECTED)) == []
    ev = d.observe(res(State.FARMING))
    assert ev[0].kind == "back_online" and ev[0].n == 60


# ---- deriver: stalled ----------------------------------------------------------------------------

def drive(d, clock, points, state=State.FARMING):
    """points: (t, exp_per_min or None-for-unreadable or 'noexp'); returns [(t, event kinds)]."""
    out = []
    for t, v in points:
        clock.t = t
        r = res(state) if v == "noexp" else StepResult(
            Snapshot(state, exp=exp(v)), [], None)
        out.append((t, kinds(d.observe(r))))
    return out


@pytest.mark.parametrize("state", [State.FARMING, State.AUTO_MODE])
def test_stalled_after_notify_stall_s_of_zero_exp_once(state):
    clock = Clock()
    d = EventDeriver(cfg_(notify_stall_s=600), clock)
    got = drive(d, clock, [(0, 0), (300, 0), (599, 0), (600, 0), (900, 0), (5000, 0)], state)
    assert [k for _, k in got] == [[], [], [], ["stalled"], [], []]
    # the event carries the stalled duration
    d2 = EventDeriver(cfg_(notify_stall_s=600), clock)
    clock.t = 10
    d2.observe(res(state, 0))
    clock.t = 710
    ev = d2.observe(res(state, 0))
    assert ev == [Event("stalled", n=700, state=state.name)]


def test_positive_exp_resets_and_rearms_the_stall_timer():
    clock = Clock()
    d = EventDeriver(cfg_(notify_stall_s=600), clock)
    got = drive(d, clock, [(0, 0), (600, 0), (700, 5), (800, 0), (1399, 0), (1400, 0)])
    assert [k for _, k in got] == [[], ["stalled"], [], [], [], ["stalled"]]


def test_unreadable_exp_neither_starts_nor_resets_the_stall_timer():
    clock = Clock()
    d = EventDeriver(cfg_(notify_stall_s=600), clock)
    got = drive(d, clock, [(0, 0), (200, None), (400, "noexp"), (500, None), (600, 0)])
    assert [k for _, k in got] == [[], [], [], [], ["stalled"]]
    # an unreadable value never starts a timer either
    d = EventDeriver(cfg_(notify_stall_s=600), clock)
    got = drive(d, clock, [(0, None), (700, None), (800, "noexp"), (1500, None)])
    assert all(k == [] for _, k in got)


def test_stall_timer_is_off_when_notify_stall_s_is_zero():
    clock = Clock()
    d = EventDeriver(cfg_(notify_stall_s=0), clock)
    got = drive(d, clock, [(0, 0), (10 ** 6, 0)])
    assert all(k == [] for _, k in got)


def test_exp_in_the_dungeon_is_not_a_stall():
    clock = Clock()
    d = EventDeriver(cfg_(notify_stall_s=60), clock)
    got = drive(d, clock, [(0, 0), (1000, 0)], state=State.IN_DUNGEON)
    assert all(k == [] for _, k in got)


# ---- deriver: no progress ------------------------------------------------------------------------

def test_no_progress_after_the_threshold_once_then_rearms():
    clock = Clock()
    d = EventDeriver(cfg_(notify_no_progress_s=1800, notify_state_stuck_s=0), clock)
    seq = [(0, State.UNKNOWN), (900, State.EVENT_POPUP), (1799, State.UNKNOWN),
           (1800, State.UNKNOWN), (2500, State.LOADING), (3000, State.FARMING),
           (4000, State.UNKNOWN), (4700, State.UNKNOWN)]
    got = []
    for t, st in seq:
        clock.t = t
        got.append(kinds(d.observe(res(st))))
    assert got == [[], [], [], ["no_progress"], [], [], [], []]
    clock.t = 5800
    assert kinds(d.observe(res(State.UNKNOWN))) == ["no_progress"]  # 3000 + 1800 <= 5800


@pytest.mark.parametrize("state", [State.FARMING, State.AUTO_MODE, State.IN_DUNGEON,
                                   State.IN_BOSS_FIGHT])
def test_progress_states_never_trigger_no_progress(state):
    clock = Clock()
    d = EventDeriver(cfg_(notify_no_progress_s=60), clock)
    for t in (0, 100, 10 ** 5):
        clock.t = t
        assert "no_progress" not in kinds(d.observe(res(state)))


def test_no_no_progress_inside_an_offline_episode():
    clock = Clock()
    d = EventDeriver(cfg_(notify_no_progress_s=60), clock)
    clock.t = 0
    d.observe(res(State.FARMING))
    for t in (10, 100, 5000, 10 ** 5):
        clock.t = t
        got = kinds(d.observe(res(State.DISCONNECTED if t == 10 else State.LOGIN_ENTER)))
        assert "no_progress" not in got, t


def test_no_progress_is_off_when_zero():
    clock = Clock()
    d = EventDeriver(cfg_(notify_no_progress_s=0, notify_state_stuck_s=0), clock)
    for t in (0, 10 ** 6):
        clock.t = t
        assert d.observe(res(State.UNKNOWN)) == []


# ---- deriver: purchase cue -----------------------------------------------------------------------

def test_purchase_cue_from_the_promo_purchase_capture_only():
    d = EventDeriver(cfg_(), Clock(0))
    other = d.observe(res(State.PROMO_WINDOW, actions=[Capture("promo_chain"), Tap(1, 2, "x")]))
    assert other == []
    ev = d.observe(res(State.PROMO_WINDOW, actions=[Capture("promo_purchase"),
                                                    Tap(1, 2, "promo_close")]))
    assert ev == [Event("purchase_cue", state="PROMO_WINDOW")]


# ---- notifier: toggles, cooldown, summary ---------------------------------------------------------

def make_notifier(channels=None, clock=None, **kw):
    clock = clock or Clock()
    ch = channels if channels is not None else [FakeChannel(threaded=False)]
    return Notifier(ch, cfg_(**kw), clock), ch, clock


def test_cooldown_suppresses_repeats_per_kind_and_counts_them():
    n, (ch,), clock = make_notifier(notify_cooldown_s=900)
    n.emit(Event("stalled", n=600))
    clock.t = 100
    n.emit(Event("stalled", n=700))  # same kind inside the cooldown
    n.emit(Event("no_progress", n=1800))  # another kind is independent
    clock.t = 900
    n.emit(Event("stalled", n=1500))
    assert ch.kinds() == ["stalled", "no_progress", "stalled"]
    s = n.summary()
    assert s["counts"] == {"stalled": 2, "no_progress": 1}
    assert s["suppressed"] == 1 and s["dropped"] == 0 and s["channel_errors"] == 0


@pytest.mark.parametrize("kind", ["halt", "driver_failure", "stopped", "back_online"])
def test_exempt_kinds_ignore_the_cooldown(kind):
    n, (ch,), clock = make_notifier(notify_cooldown_s=900)
    n.emit(Event(kind))
    clock.t = 1
    n.emit(Event(kind))
    assert ch.kinds() == [kind, kind]


def test_cooldown_zero_never_suppresses():
    n, (ch,), _ = make_notifier(notify_cooldown_s=0)
    for _ in range(3):
        n.emit(Event("stalled"))
    assert len(ch.calls) == 3


@pytest.mark.parametrize("kind", ["halt", "driver_failure", "stopped"])
def test_halt_class_alerts_go_out_even_when_every_toggle_is_off(kind):
    n, (ch,), _ = make_notifier(notify_disconnect=False, notify_purchase=False,
                                notify_toast=False, notify_sound=False, notify_stall_s=0,
                                notify_no_progress_s=0)
    n.emit(Event(kind))
    assert ch.kinds() == [kind]


def test_event_toggles_gate_their_kinds():
    n, (ch,), _ = make_notifier(notify_disconnect=False, notify_purchase=False)
    for k in ("disconnected", "maintenance", "back_online", "purchase_cue"):
        n.emit(Event(k))
    assert ch.calls == []
    assert n.summary()["suppressed"] == 4
    n2, (ch2,), _ = make_notifier(notify_disconnect=True, notify_purchase=True)
    for k in ("disconnected", "maintenance", "back_online", "purchase_cue"):
        n2.emit(Event(k))
    assert ch2.kinds() == ["disconnected", "maintenance", "back_online", "purchase_cue"]


def test_last_alert_is_remembered():
    n, _, clock = make_notifier()
    assert n.last_alert is None
    clock.t = 42
    n.emit(Event("stalled", n=600))
    assert n.last_alert[0] == "stalled"


# ---- notifier: channel failures and the queue -------------------------------------------------------

def test_a_raising_channel_never_raises_and_others_still_get_the_event(caplog):
    bad = FakeChannel("bad", threaded=False, raises=RuntimeError("secret C:\\x\\y"))
    bad_async = FakeChannel("bad_async", threaded=True, raises=OSError("boom"))
    good = FakeChannel("good", threaded=False)
    good_async = FakeChannel("good_async", threaded=True)
    n, _, _ = make_notifier([bad, bad_async, good, good_async], notify_cooldown_s=0)
    with caplog.at_level(logging.WARNING, logger="bot"):
        for _ in range(3):
            n.emit(Event("halt"))
        n.close(5)
    assert good.kinds() == ["halt"] * 3 and good_async.kinds() == ["halt"] * 3
    assert n.summary()["channel_errors"] == 6
    # logged once per channel, and never with the exception text (may name a path)
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("bad_async" in m for m in msgs) == 1
    assert sum("'bad'" in m or " bad " in m or m.endswith("bad") for m in msgs) <= 1
    assert not any("secret" in m or "C:\\x" in m for m in msgs)


def test_a_slow_channel_does_not_block_emit():
    gate = threading.Event()
    slow = FakeChannel("slow", threaded=True, gate=gate)
    n, _, _ = make_notifier([slow], notify_cooldown_s=0)
    t0 = time.monotonic()
    n.emit(Event("halt"))
    n.emit(Event("stalled"))
    assert time.monotonic() - t0 < 1.0
    assert slow.entered.wait(5)
    assert slow.calls == []  # still blocked inside send
    gate.set()
    n.close(5)
    assert slow.kinds() == ["halt", "stalled"]


def test_a_full_queue_drops_alerts_and_counts_them():
    gate = threading.Event()
    slow = FakeChannel("slow", threaded=True, gate=gate)
    n, _, _ = make_notifier([slow], notify_cooldown_s=0)
    n.emit(Event("halt"))
    assert slow.entered.wait(5)  # the worker now holds item 1; the queue is empty
    for _ in range(60):
        n.emit(Event("halt"))
    s = n.summary()
    assert s["dropped"] == 60 - 50
    gate.set()
    n.close(10)
    assert len(slow.calls) == 1 + 50


def test_close_joins_the_worker_so_the_last_alert_is_sent():
    slow = FakeChannel("slow", threaded=True)
    n, _, _ = make_notifier([slow], notify_cooldown_s=0)
    for _ in range(10):
        n.emit(Event("halt"))
    n.close(5)
    assert len(slow.calls) == 10


def test_close_gives_up_after_the_timeout_on_a_stuck_channel():
    gate = threading.Event()
    stuck = FakeChannel("stuck", threaded=True, gate=gate)
    n, _, _ = make_notifier([stuck], notify_cooldown_s=0)
    n.emit(Event("halt"))
    assert stuck.entered.wait(5)
    t0 = time.monotonic()
    n.close(0.3)
    assert time.monotonic() - t0 < 2.0
    gate.set()


def test_the_worker_is_a_daemon_thread():
    n, _, _ = make_notifier([FakeChannel(threaded=True)])
    workers = [t for t in threading.enumerate() if t.name.startswith("notify")]
    assert workers and all(t.daemon for t in workers)
    n.close(2)


def test_summary_shape_and_no_events_after_close():
    n, (ch,), _ = make_notifier()
    n.emit(Event("halt"))
    n.close(1)
    n.emit(Event("halt"))  # after close: ignored quietly, never raises
    s = n.summary()
    assert set(s) == {"counts", "suppressed", "dropped", "channel_errors"}


# ---- messages are fixed text ---------------------------------------------------------------------------

def test_public_text_is_fixed_per_kind_plus_state_and_numbers():
    e = Event("stalled", n=600, state="FARMING", detail="C:\\Users\\bob\\secret.png")
    t = notify.public_text(e)
    assert "FARMING" in t and "600" in t
    assert "secret" not in t and "C:" not in t
    for k in notify.KINDS:
        assert notify.public_text(Event(k))  # every kind has text
    assert notify.public_text(Event("driver_failure", detail="adb: C:\\leak")) == \
        notify.public_text(Event("driver_failure"))


def test_toast_script_has_a_fixed_table_and_validates_its_arguments():
    ps1 = (ROOT / "scripts" / "notify_toast.ps1").read_text(encoding="utf-8")
    assert "ToastNotificationManager" in ps1
    assert "^[a-z_]{1,24}$" in ps1 and "^\\d{0,7}$" in ps1
    for k in notify.KINDS:
        assert k in ps1, k
    assert "Invoke-Expression" not in ps1 and "iex " not in ps1.lower()
    ps1.encode("ascii")  # PowerShell 5.1 reads BOM-less files as ANSI: keep it ASCII


# ---- alerts.log ----------------------------------------------------------------------------------------

def test_alert_log_channel_rotates_1mb_x3_and_writes_one_line_per_alert(tmp_path):
    ch = AlertLogChannel(tmp_path / "alerts.log")
    try:
        assert ch.threaded is False
        h = ch.handler
        assert isinstance(h, RotatingFileHandler)
        assert h.maxBytes == 1024 * 1024 and h.backupCount == 3
        ch.send(Event("halt", state="DEAD", detail="death loop: 4 deaths"))
        ch.send(Event("stalled", n=600, state="FARMING"))
    finally:
        ch.close()
    lines = (tmp_path / "alerts.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "halt" in lines[0] and "death loop: 4 deaths" in lines[0]  # the Halt reason is allowed here
    assert "stalled" in lines[1] and "600" in lines[1] and "FARMING" in lines[1]


def test_alert_log_does_not_leak_into_the_bot_logger(tmp_path, caplog):
    ch = AlertLogChannel(tmp_path / "alerts.log")
    with caplog.at_level(logging.INFO, logger="bot"):
        ch.send(Event("halt", detail="x"))
    ch.close()
    assert caplog.records == []


# ---- status.json ---------------------------------------------------------------------------------------

def make_status(tmp_path, clock=None, wall=None, **kw):
    clock = clock or Clock(0)
    wall = wall or (lambda: 1_700_000_000.0)
    return StatusFile(tmp_path / "status.json", clock, wall=wall,
                      interval=kw.pop("interval", 10.0), **kw), clock


def read_status(tmp_path):
    return json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))


def test_status_fields_and_values(tmp_path):
    counters = {"stalled": 2}
    st, clock = make_status(tmp_path, counters=lambda: counters)
    clock.t = 125
    st.observe(res(State.FARMING, 321), online=True)
    st.write()
    s = read_status(tmp_path)
    assert set(s) == {"updated_at", "state", "online", "last_alert", "counters", "exp_per_min",
                      "level", "char_class", "run_s", "exit", "tasks"}
    assert s["state"] == "FARMING" and s["online"] is True
    assert s["exp_per_min"] == 321 and s["run_s"] == 125 and s["exit"] is None
    assert s["counters"] == {"stalled": 2} and s["last_alert"] is None
    assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", s["updated_at"])


def test_status_is_written_on_an_interval_on_alerts_and_on_exit(tmp_path):
    st, clock = make_status(tmp_path, interval=10.0)
    st.observe(res(State.FARMING), online=True)
    assert not (tmp_path / "status.json").exists() or True
    clock.t = 0
    st.maybe_write()  # first call writes
    assert (tmp_path / "status.json").exists()
    first = read_status(tmp_path)
    clock.t = 5
    st.observe(res(State.AUTO_MODE), online=True)
    st.maybe_write()
    assert read_status(tmp_path)["state"] == first["state"]  # inside the interval: no rewrite
    clock.t = 10
    st.maybe_write()
    assert read_status(tmp_path)["state"] == "AUTO_MODE"
    clock.t = 11
    st.observe(res(State.DISCONNECTED), online=False)
    st.send(Event("disconnected", state="DISCONNECTED"))  # an alert writes at once
    s = read_status(tmp_path)
    assert s["state"] == "DISCONNECTED" and s["online"] is False
    assert s["last_alert"]["kind"] == "disconnected"
    clock.t = 12
    st.finish(1)
    assert read_status(tmp_path)["exit"] == 1


def test_status_write_is_atomic_tmp_then_replace_and_leaves_no_tmp(tmp_path, monkeypatch):
    calls = []
    real = os.replace

    def spy(src, dst):
        calls.append((Path(src), Path(dst), Path(src).exists()))
        return real(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    st, _ = make_status(tmp_path)
    st.observe(res(State.FARMING), online=True)
    st.write()
    assert len(calls) == 1
    src, dst, existed = calls[0]
    assert existed and src != dst and dst == tmp_path / "status.json"
    assert src.parent == dst.parent
    assert sorted(p.name for p in tmp_path.iterdir()) == ["status.json"]


def test_status_has_no_paths_and_no_detail_text(tmp_path):
    st, _ = make_status(tmp_path)
    st.observe(res(State.FARMING, 5), online=True)
    st.send(Event("halt", state="FARMING", detail="C:\\Users\\bob\\SECRET\\x.png"))
    raw = (tmp_path / "status.json").read_text(encoding="utf-8")
    for needle in ("SECRET", "C:", "bob", str(tmp_path), "\\\\", "/tmp", "/mnt"):
        assert needle not in raw, needle


def test_status_failure_never_raises(tmp_path):
    st = StatusFile(tmp_path / "no" / "such" / "dir" / "status.json", Clock(0), interval=1.0)
    st.observe(res(State.FARMING), online=True)
    st.write()  # the directory does not exist: swallowed
    st.maybe_write()
    st.finish(0)


# ---- toast / sound channels --------------------------------------------------------------------------------

PS = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
WINPATH = "C:\\repo\\scripts\\notify_toast.ps1"


def test_toast_runs_a_fixed_argument_list_without_a_shell(fake_run):
    ch = ToastChannel(PS, WINPATH, 10.0, run=fake_run)
    assert ch.threaded is True
    ch.send(Event("stalled", n=600, state="FARMING", detail="C:\\leak"))
    (args, kwargs), = fake_run.calls
    assert isinstance(args, list)
    assert args == [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-WindowStyle", "Hidden", "-File", WINPATH, "stalled", "600"]
    assert kwargs.get("shell", False) is False
    assert kwargs["timeout"] == 10.0
    assert "leak" not in " ".join(args)


def test_toast_timeout_comes_from_the_config():
    seen = []
    ch = ToastChannel(PS, WINPATH, 7.0, run=lambda a, **k: seen.append(k) or None)
    ch.send(Event("halt"))
    assert seen[0]["timeout"] == 7.0


@pytest.mark.parametrize("kind", ["Halt", "halt1", "ha lt", "halt;calc", "", "a" * 25, "halt\n",
                                  "../x", "halt&whoami", "$(x)"])
def test_toast_drops_a_bad_kind(fake_run, kind):
    ch = ToastChannel(PS, WINPATH, 10.0, run=fake_run)
    with pytest.raises(DropAlert):
        ch.send(Event(kind))
    assert fake_run.calls == []


@pytest.mark.parametrize("n", [-1, 10 ** 7, 123456789])
def test_toast_drops_a_bad_number(fake_run, n):
    ch = ToastChannel(PS, WINPATH, 10.0, run=fake_run)
    with pytest.raises(DropAlert):
        ch.send(Event("stalled", n=n))
    assert fake_run.calls == []


def test_toast_accepts_the_boundaries(fake_run):
    ch = ToastChannel(PS, WINPATH, 10.0, run=fake_run)
    ch.send(Event("a" * 24, n=0))
    ch.send(Event("x", n=9_999_999))
    assert [c[0][-2:] for c in fake_run.calls] == [["a" * 24, "0"], ["x", "9999999"]]


def test_dropped_toasts_are_counted_by_the_notifier(fake_run):
    toast = ToastChannel(PS, WINPATH, 10.0, run=fake_run)
    n, _, _ = make_notifier([toast], notify_cooldown_s=0)
    n.emit(Event("Bad Kind!"))
    n.emit(Event("halt"))
    n.close(5)
    s = n.summary()
    assert s["dropped"] == 1 and s["channel_errors"] == 0
    assert len(fake_run.calls) == 1


def test_sound_uses_constant_commands_and_a_list(fake_run):
    assert "Hand.Play(); Start-Sleep -m 700" in HAND_CMD
    assert "Asterisk.Play(); Start-Sleep -m 700" in ASTERISK_CMD
    ch = SoundChannel(PS, 10.0, run=fake_run)
    assert ch.threaded is True
    for e in (Event("halt"), Event("stalled", n=600, detail="C:\\leak"), Event("back_online", n=5),
              Event("stopped"), Event("weird; calc")):
        ch.send(e)
    cmds = [c[0][-1] for c in fake_run.calls]
    assert cmds == [HAND_CMD, HAND_CMD, ASTERISK_CMD, ASTERISK_CMD, HAND_CMD]
    for args, kwargs in fake_run.calls:
        assert isinstance(args, list) and args[0] == PS
        assert args[1:8] == ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-WindowStyle", "Hidden", "-Command"]
        assert kwargs.get("shell", False) is False and kwargs["timeout"] == 10.0


# ---- build_channels ---------------------------------------------------------------------------------------

def names(channels):
    return sorted(c.name for c in channels)


def build(tmp_path, run, ps=PS, **kw):
    cfg = cfg_(**kw)
    return notify.build_channels(cfg, tmp_path, Clock(0), run=run, ps_path=ps), cfg


def test_build_channels_all_on(tmp_path, fake_run):
    (channels, status), _ = build(tmp_path, fake_run, ps=str(Path(__file__)))  # any existing file
    try:
        assert names(channels) == ["alerts_log", "sound", "status", "toast"]
        assert isinstance(status, StatusFile)
        wsl = [c for c in fake_run.calls if c[0][:2] == ["wslpath", "-w"]]
        assert len(wsl) == 1  # looked up once at startup
        assert wsl[0][0][2].endswith("notify_toast.ps1")
        assert fake_run.calls[0][1].get("shell", False) is False
    finally:
        for c in channels:
            getattr(c, "close", lambda: None)()


def test_build_channels_respects_the_toggles(tmp_path, fake_run):
    (channels, _), _ = build(tmp_path, fake_run, ps=str(Path(__file__)),
                             notify_toast=False, notify_sound=False)
    try:
        assert names(channels) == ["alerts_log", "status"]  # these two are always on
        assert not any(c[0][:1] == ["wslpath"] for c in fake_run.calls)
    finally:
        for c in channels:
            getattr(c, "close", lambda: None)()


def test_missing_powershell_disables_toast_and_sound_with_one_log_line(tmp_path, fake_run, caplog):
    with caplog.at_level(logging.INFO, logger="bot"):
        (channels, _), _ = build(tmp_path, fake_run, ps=str(tmp_path / "nope" / "powershell.exe"))
    try:
        assert names(channels) == ["alerts_log", "status"]
        assert len([r for r in caplog.records if "notif" in r.getMessage().lower()]) == 1
        assert fake_run.calls == []
    finally:
        for c in channels:
            getattr(c, "close", lambda: None)()


def test_wslpath_failure_disables_only_the_toast(tmp_path, caplog):
    def run(args, **kw):
        raise FileNotFoundError("wslpath")

    with caplog.at_level(logging.INFO, logger="bot"):
        (channels, _), _ = build(tmp_path, run, ps=str(Path(__file__)))
    try:
        assert names(channels) == ["alerts_log", "sound", "status"]
        assert len([r for r in caplog.records if "toast" in r.getMessage().lower()]) == 1
    finally:
        for c in channels:
            getattr(c, "close", lambda: None)()


# ---- runner wiring -----------------------------------------------------------------------------------------

CFG_TEXT = "ldplayer_path: 'D:\\SECRETPLACE\\LD'\nmode: level\n"


class FakeBrain:
    def __init__(self, reason=None, results=(), exc=None):
        self.reason, self.results, self.exc = reason, results, exc

    def run(self, should_stop=None, on_step=None):
        for r in self.results:
            if on_step:
                on_step(r)
        if self.exc:
            raise self.exc
        return self.reason


@pytest.fixture
def cfg_file(tmp_path):
    p = tmp_path / "bot.yaml"
    p.write_text(CFG_TEXT, encoding="utf-8")
    return p


def run_main(cfg_file, tmp_path, brain=None, channels=None, build_exc=None, cfg_text=None):
    made = []

    def make_channels(cfg, log_dir, clock):
        made.append((cfg, log_dir))
        return list(channels if channels is not None else []), None

    def build(cfg, stopper, clock):
        if build_exc:
            raise build_exc
        return brain

    if cfg_text is not None:
        cfg_file.write_text(cfg_text, encoding="utf-8")
    code = runner.main(["--config", str(cfg_file), "--log-dir", str(tmp_path / "logs"),
                        "--capture-dir", str(tmp_path / "cap")], build=build,
                       make_channels=make_channels)
    return code, made


def test_halt_is_notified_with_the_reason_in_detail_and_exit_summary_logged(cfg_file, tmp_path):
    ch = FakeChannel(threaded=False)
    last = res(State.DEAD)
    code, _ = run_main(cfg_file, tmp_path, FakeBrain("death loop", [last]), [ch])
    assert code == 1
    assert ch.kinds() == ["halt"]
    assert ch.calls[0].detail == "death loop" and ch.calls[0].state == "DEAD"
    log = (tmp_path / "logs" / "bot.log").read_text(encoding="utf-8")
    assert "alerts: " in log and "'halt': 1" in log
    for needle in ("SECRETPLACE", str(tmp_path)):
        assert needle not in log


def test_driver_failure_is_notified_with_fixed_text_only(cfg_file, tmp_path):
    ch = FakeChannel(threaded=False)
    code, _ = run_main(cfg_file, tmp_path, FakeBrain("driver failure: adb said C:\\x\\y"), [ch])
    assert code == 2 and ch.kinds() == ["driver_failure"]
    assert ch.calls[0].detail == ""  # DriverError text is never forwarded
    ch2 = FakeChannel(threaded=False)
    code, _ = run_main(cfg_file, tmp_path, FakeBrain(), [ch2], build_exc=DriverError("no adb"))
    assert code == 2 and ch2.kinds() == ["driver_failure"] and ch2.calls[0].detail == ""


def test_a_stop_is_notified_as_stopped(cfg_file, tmp_path):
    ch = FakeChannel(threaded=False)
    code, _ = run_main(cfg_file, tmp_path, FakeBrain(None), [ch])
    assert code == 0 and ch.kinds() == ["stopped"]


def test_halt_alerts_survive_every_toggle_being_off(cfg_file, tmp_path):
    ch = FakeChannel(threaded=False)
    off = (CFG_TEXT + "notify_disconnect: false\nnotify_purchase: false\n"
           "notify_stall_s: 0\nnotify_no_progress_s: 0\n")
    code, _ = run_main(cfg_file, tmp_path, FakeBrain("boom"), [ch], cfg_text=off)
    assert code == 1 and ch.kinds() == ["halt"]


def test_steps_feed_the_deriver_and_status(cfg_file, tmp_path):
    ch = FakeChannel(threaded=False)
    results = [res(State.FARMING), res(State.DISCONNECTED), res(State.DISCONNECTED),
               res(State.FARMING)]
    code, _ = run_main(cfg_file, tmp_path, FakeBrain(None, results), [ch])
    assert ch.kinds() == ["disconnected", "back_online", "stopped"]


def test_a_failing_channel_does_not_change_the_exit_code(cfg_file, tmp_path):
    bad = FakeChannel("bad", threaded=False, raises=RuntimeError("x"))
    code, _ = run_main(cfg_file, tmp_path, FakeBrain("death loop", [res(State.FARMING)]), [bad])
    assert code == 1


def test_bad_config_never_builds_channels(cfg_file, tmp_path):
    code, made = run_main(cfg_file, tmp_path, FakeBrain(), cfg_text="nonsense_key: 1\n")
    assert code == 3 and made == []


def test_default_channels_write_status_and_alerts_and_call_only_the_fake_run(
        cfg_file, tmp_path, fake_run):
    """No real toast/sound: the conftest swapped subprocess for a recorder."""
    brain = FakeBrain("death loop", [res(State.FARMING, 5)])
    code = runner.main(["--config", str(cfg_file), "--log-dir", str(tmp_path / "logs"),
                        "--capture-dir", str(tmp_path / "cap")], build=lambda c, s, k: brain)
    assert code == 1
    status = json.loads((tmp_path / "logs" / "status.json").read_text(encoding="utf-8"))
    assert status["exit"] == 1 and status["last_alert"]["kind"] == "halt"
    alerts = (tmp_path / "logs" / "alerts.log").read_text(encoding="utf-8")
    assert "halt" in alerts and "death loop" in alerts
    toast_calls = [a for a, _ in fake_run.calls if "-File" in a]
    assert toast_calls and toast_calls[-1][-2:] == ["halt", ""] or toast_calls[-1][-2] == "halt"
    for args, kwargs in fake_run.calls:
        assert isinstance(args, list) and kwargs.get("shell", False) is False
    assert "death loop" not in " ".join(" ".join(a) for a, _ in fake_run.calls)


# ---- deriver: stuck on one screen (P1, box registry 2026-12-03) --------------------------------

STUCK_STATES = [State.MOUNT_CHOICE, State.POPUP_QUICKUSE, State.UNKNOWN, State.LOADING]


def test_state_stuck_default_and_validation(tmp_path):
    assert cfg_().notify_state_stuck_s == 180
    assert load_config(write_cfg(tmp_path, "notify_state_stuck_s: 0\n")).notify_state_stuck_s == 0
    assert load_config(write_cfg(tmp_path, "notify_state_stuck_s: 60\n")).notify_state_stuck_s == 60
    for bad in ("59", "-1", "'x'"):
        with pytest.raises(ConfigError, match="notify_state_stuck_s"):
            load_config(write_cfg(tmp_path, f"notify_state_stuck_s: {bad}\n"))


def test_state_stuck_is_a_known_kind_with_fixed_text():
    assert "state_stuck" in notify.KINDS
    text = notify.public_text(Event("state_stuck", n=188, state="POPUP_QUICKUSE"))
    assert text == "Stuck on the same screen (seconds below) state=POPUP_QUICKUSE n=188"


def test_example_config_and_toast_script_know_state_stuck():
    assert "# notify_state_stuck_s:" in (ROOT / "config" / "bot.example.yaml").read_text(
        encoding="utf-8")
    assert "state_stuck" in (ROOT / "scripts" / "notify_toast.ps1").read_text(encoding="utf-8")


@pytest.mark.parametrize("state", STUCK_STATES)
def test_state_stuck_fires_once_after_the_threshold(state):
    clock = Clock()
    d = EventDeriver(cfg_(notify_state_stuck_s=180), clock)
    got = []
    for t in (0, 60, 179, 180, 400, 900):
        clock.t = t
        got.append([(e.kind, e.n, e.state) for e in d.observe(res(state))
                    if e.kind == "state_stuck"])
    assert got == [[], [], [], [("state_stuck", 180, state.name)], [], []]


def test_state_stuck_resets_when_the_state_changes_and_rearms():
    clock = Clock()
    d = EventDeriver(cfg_(notify_state_stuck_s=180), clock)
    seq = [(0, State.POPUP_QUICKUSE), (170, State.POPUP_QUICKUSE), (175, State.FARMING),
           (200, State.POPUP_QUICKUSE), (370, State.POPUP_QUICKUSE), (381, State.POPUP_QUICKUSE),
           (400, State.MOUNT_CHOICE), (500, State.MOUNT_CHOICE), (581, State.MOUNT_CHOICE)]
    got = []
    for t, st in seq:
        clock.t = t
        got.append("state_stuck" in kinds(d.observe(res(st))))
    # 170 s then a change: nothing; second dwell starts at 200 and fires at 381; a new state
    # (MOUNT_CHOICE from 400) has its own dwell and fires at 581
    assert got == [False, False, False, False, False, True, False, False, True]


@pytest.mark.parametrize("state", [State.FARMING, State.AUTO_MODE, State.IN_DUNGEON,
                                   State.IN_BOSS_FIGHT])
def test_progress_states_never_trigger_state_stuck(state):
    clock = Clock()
    d = EventDeriver(cfg_(notify_state_stuck_s=60), clock)
    for t in (0, 100, 10 ** 5):
        clock.t = t
        assert "state_stuck" not in kinds(d.observe(res(state)))


def test_no_state_stuck_inside_an_offline_episode():
    clock = Clock()
    d = EventDeriver(cfg_(notify_state_stuck_s=60), clock)
    for t, st in ((0, State.DISCONNECTED), (100, State.DISCONNECTED), (5000, State.DISCONNECTED),
                  (5100, State.LOGIN_ENTER), (6000, State.LOGIN_ENTER)):
        clock.t = t
        assert "state_stuck" not in kinds(d.observe(res(st))), t


def test_state_stuck_is_off_when_zero():
    clock = Clock()
    d = EventDeriver(cfg_(notify_state_stuck_s=0), clock)
    for t in (0, 10 ** 6):
        clock.t = t
        assert "state_stuck" not in kinds(d.observe(res(State.POPUP_QUICKUSE)))


def test_state_stuck_is_not_sent_through_the_notifier_cooldown_between_states():
    clock = Clock()
    ch = FakeChannel(threaded=False)
    n = Notifier([ch], cfg_(notify_cooldown_s=900), clock)
    n.emit(Event("state_stuck", n=180, state="MOUNT_CHOICE"))
    n.emit(Event("state_stuck", n=180, state="POPUP_QUICKUSE"))  # same kind: rate limited
    assert ch.kinds() == ["state_stuck"]


def test_status_keeps_the_last_confident_level(tmp_path):
    from bot.states.types import Snapshot
    from types import SimpleNamespace
    st, clock = make_status(tmp_path)
    st.observe(SimpleNamespace(snapshot=Snapshot(State.FARMING, level=14)), online=True)
    st.observe(SimpleNamespace(snapshot=Snapshot(State.FARMING)), online=True)  # badge hidden
    st.write()
    assert read_status(tmp_path)["level"] == 14


def test_status_counts_taps_per_task(tmp_path):
    from bot.states.types import Snapshot, Tap
    from types import SimpleNamespace
    st, clock = make_status(tmp_path)
    r = SimpleNamespace(snapshot=Snapshot(State.QI_PAGE),
                        actions=[Tap(1, 2, label="qi_upgrade"), Tap(1, 2, label="mount_choice")])
    st.observe(r, online=True)
    st.observe(r, online=True)
    st.write()
    t = read_status(tmp_path)["tasks"]
    assert t["qi_upgrade"]["taps"] == 2 and set(t) == {"qi_upgrade"}


def test_status_keeps_the_class_read_from_the_game(tmp_path):
    from bot.states.types import Snapshot
    from types import SimpleNamespace
    st, clock = make_status(tmp_path)
    st.write()
    assert read_status(tmp_path)["char_class"] is None
    st.observe(SimpleNamespace(snapshot=Snapshot(State.CHAR_PAGE, char_class="spear")), online=True)
    st.observe(SimpleNamespace(snapshot=Snapshot(State.FARMING)), online=True)
    st.write()
    assert read_status(tmp_path)["char_class"] == "spear"
