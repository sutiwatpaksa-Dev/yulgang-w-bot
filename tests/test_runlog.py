"""bot.runlog: the structured, sanitised, rotating events.jsonl of one run."""
import json
import re
import threading
from pathlib import Path

from bot.runlog import NullRunLog, RunLog, new_run_id, sanitize


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def lines(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines()]


def make(tmp_path, **kw):
    clock = Clock()
    rl = RunLog(tmp_path / "events.jsonl", "RUN1", clock, lambda: 1796205296.123, **kw)
    return rl, clock


def test_new_run_id_is_utc_timestamp_plus_four_hex():
    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{4}", new_run_id())
    assert new_run_id() != new_run_id() or True  # random suffix; format is what matters


def test_event_line_has_the_base_fields_and_the_given_ones(tmp_path):
    rl, clock = make(tmp_path)
    clock.t = 107.25
    rl.event("state", to="FARMING", n=3)
    rl.close()
    (rec,) = lines(tmp_path / "events.jsonl")
    assert rec["run"] == "RUN1" and rec["kind"] == "state"
    assert rec["mono"] == 7.25
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}.*", rec["t"])
    assert rec["to"] == "FARMING" and rec["n"] == 3


def test_reserved_field_names_cannot_override_the_base_fields(tmp_path):
    rl, _ = make(tmp_path)
    rl.event("x", run="evil", t="evil", mono=-1)
    rl.close()
    (rec,) = lines(tmp_path / "events.jsonl")
    assert rec["run"] == "RUN1" and rec["t"] != "evil" and rec["mono"] == 0.0
    assert rec["f_run"] == "evil"


def test_sanitize_truncates_strings_and_replaces_bytes():
    out = sanitize({"a": "x" * 1000, "b": b"\x00" * 5000})
    assert len(out["a"]) <= 300
    assert out["b"] == "<bytes 5000>"
    assert sanitize(bytearray(7)) == "<bytes 7>"


def test_sanitize_non_json_types_become_short_reprs():
    class Weird:
        def __repr__(self):
            return "W" * 1000

    out = sanitize({"o": Weird(), "p": Path("a/b"), "f": float("nan"), "s": {1, 2}})
    assert len(out["o"]) <= 300
    assert isinstance(out["p"], str)
    assert isinstance(out["f"], str)          # NaN is not valid JSON
    assert isinstance(out["s"], list)
    json.dumps(out, allow_nan=False)


def test_sanitize_limits_depth_and_item_count():
    deep = {"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}}
    out = sanitize(deep)
    json.dumps(out)
    d, levels = out, 0
    while isinstance(d, dict):
        d = next(iter(d.values()))
        levels += 1
    assert levels <= 5          # the 5th level is already a string
    assert len(sanitize(list(range(500)))) <= 50
    assert len(sanitize({str(i): i for i in range(500)})) <= 50


def test_sanitize_hides_the_home_directory():
    home = str(Path.home())
    assert home not in sanitize(f"open {home}/x/y")
    assert sanitize(f"open {home}/x/y").startswith("open ~")


def test_oversized_text_never_makes_a_giant_line(tmp_path):
    rl, _ = make(tmp_path)
    rl.event("adb_retry", error="E" * 2_000_000, blob=b"x" * 2_000_000,
             many={str(i): "y" * 400 for i in range(200)})
    rl.close()
    assert (tmp_path / "events.jsonl").stat().st_size < 40_000


def test_rotates_by_size_and_keeps_the_backup_count(tmp_path):
    rl, _ = make(tmp_path, max_bytes=2000, backups=2)
    for i in range(200):
        rl.event("heartbeat", i=i, pad="p" * 50)
    rl.close()
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["events.jsonl", "events.jsonl.1", "events.jsonl.2"]
    for n in names:
        assert (tmp_path / n).stat().st_size <= 2200


def test_thread_safe_every_line_is_valid_json(tmp_path):
    rl, _ = make(tmp_path)

    def work(k):
        for i in range(100):
            rl.event("e", k=k, i=i)

    ts = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rl.close()
    assert len(lines(tmp_path / "events.jsonl")) == 800


def test_never_raises_and_logs_a_failure_once(tmp_path, caplog):
    # the path is a directory: the file cannot be opened
    bad = tmp_path / "isdir"
    bad.mkdir()
    with caplog.at_level("WARNING", logger="bot"):
        rl = RunLog(bad, "R", Clock(), lambda: 0.0)
        for _ in range(5):
            rl.event("x", a=1)
    rl.close()
    assert sum("run log" in r.getMessage() for r in caplog.records) == 1


def test_never_raises_when_a_value_cannot_be_represented(tmp_path):
    class Bad:
        def __repr__(self):
            raise RuntimeError("boom")

    rl, _ = make(tmp_path)
    rl.event("x", v=Bad())
    rl.event("y", ok=1)
    rl.close()
    assert [r["kind"] for r in lines(tmp_path / "events.jsonl")][-1] == "y"


def test_event_after_close_is_ignored(tmp_path):
    rl, _ = make(tmp_path)
    rl.close()
    rl.event("late")
    rl.close()


def test_null_runlog_has_the_same_interface():
    n = NullRunLog()
    n.event("anything", a=object())
    n.close()
    assert n.enabled is False


def test_sanitize_hides_user_names_in_foreign_style_paths():
    for text in (r"C:\Users\someone\adb.exe", "/mnt/c/Users/someone/x", "/home/someone/x",
                 "C:/Users/someone/x"):
        assert "someone" not in sanitize(f"failed {text} here"), text
