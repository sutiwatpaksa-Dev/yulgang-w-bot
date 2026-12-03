"""The run summary (run-summary.json) of an instance, shown to the panel as the optional `summary`."""
import json

from bot.control import files
from tests.test_control_service import Rig

FULL = {"run_id": "R1", "started_at": "2026-12-03T10:00:00+07:00", "ended_at": None,
        "updated_at": "2026-12-03T10:05:00+07:00", "duration_s": 300.0, "exit_code": None,
        "last_state": "FARMING", "halt_reason": None, "seconds_per_state": {"FARMING": 290.0},
        "counters": {"deaths": 1}, "driver_stats": {"calls": 9}, "driver_events": {},
        "alerts": {}, "captures": 2, "state_changes": 7, "heartbeats": 5}


def test_read_summary_keeps_only_the_small_known_fields(tmp_path):
    p = tmp_path / "run-summary.json"
    p.write_text(json.dumps({**FULL, "secret_extra": "x"}), encoding="utf-8")
    s = files.read_summary(p)
    assert s["run_id"] == "R1" and s["duration_s"] == 300.0 and s["exit_code"] is None
    assert s["last_state"] == "FARMING" and s["state_changes"] == 7
    assert s["captures"] == 2 and s["heartbeats"] == 5
    assert "secret_extra" not in s and "seconds_per_state" not in s and "counters" not in s


def test_read_summary_tolerates_missing_partial_and_wrong_shapes(tmp_path):
    p = tmp_path / "run-summary.json"
    assert files.read_summary(p) is None                      # missing
    p.write_text('{"run_id": "R1", "dur', encoding="utf-8")
    assert files.read_summary(p) is None                      # cut in the middle
    p.write_text("[1, 2]", encoding="utf-8")
    assert files.read_summary(p) is None                      # not an object
    p.write_text("{}", encoding="utf-8")
    assert files.read_summary(p) is None                      # nothing useful
    p.write_bytes(b"\xff\xfe")
    assert files.read_summary(p) is None


def test_read_summary_drops_wrongly_typed_values_and_cuts_long_text(tmp_path):
    p = tmp_path / "run-summary.json"
    p.write_text(json.dumps({"run_id": "R1", "duration_s": "long", "state_changes": True,
                             "halt_reason": "h" * 1000, "last_state": ["x"], "exit_code": 1}),
                 encoding="utf-8")
    s = files.read_summary(p)
    assert "duration_s" not in s and "state_changes" not in s and "last_state" not in s
    assert len(s["halt_reason"]) <= 200 and s["exit_code"] == 1


def test_service_rows_carry_the_summary_or_none(tmp_path):
    r = Rig(tmp_path, indexes=(0, 2), states={2: "running"})
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "run-summary.json").write_text(json.dumps(FULL), encoding="utf-8")
    r.svc.drain()
    row = {x["index"]: x for x in r.svc.state()["instances"]}
    assert row[2]["summary"]["run_id"] == "R1" and row[2]["summary"]["state_changes"] == 7
    assert row[0]["summary"] is None


def test_the_summary_of_a_finished_run_is_still_shown_for_an_idle_instance(tmp_path):
    r = Rig(tmp_path)                                  # instance 2 is idle
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    (d / "run-summary.json").write_text(json.dumps({**FULL, "exit_code": 1, "halt_reason": "boom"}),
                                        encoding="utf-8")
    r.svc.drain()
    s = r.svc.state()["instances"][0]["summary"]
    assert s["exit_code"] == 1 and s["halt_reason"] == "boom"


def test_the_summary_follows_the_file_and_a_partial_file_does_not_break_the_panel(tmp_path):
    r = Rig(tmp_path, states={2: "running"})
    d = r.cfg.paths.logs_dir(2)
    d.mkdir(parents=True)
    f = d / "run-summary.json"
    f.write_text(json.dumps(FULL), encoding="utf-8")
    r.svc.drain()
    assert r.svc.state()["instances"][0]["summary"]["state_changes"] == 7
    f.write_text(json.dumps({**FULL, "state_changes": 123456}), encoding="utf-8")   # longer file
    r.svc.drain()
    assert r.svc.state()["instances"][0]["summary"]["state_changes"] == 123456
    f.write_text('{"run_id": "R', encoding="utf-8")
    r.svc.drain()
    assert r.svc.state()["instances"][0]["summary"] is None
    f.unlink()
    r.svc.drain()
    assert r.svc.state()["instances"][0]["summary"] is None


def test_existing_row_fields_are_unchanged(tmp_path):
    r = Rig(tmp_path)
    row = r.svc.state()["instances"][0]
    for key in ("index", "label", "is_main", "state", "mode", "modes", "restarts", "last_exit",
                "last_alert", "exp_per_min", "uptime_s", "game_state", "online", "emulator",
                "note", "can"):
        assert key in row
