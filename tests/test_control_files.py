"""bot.control.files (pure readers), bot.control.emu and bot.control.preview."""
import os

import pytest

from bot.control import emu, files, preview
from bot.fleet.errors import FleetError
from tests.test_fleet_common import LD, LIST2_SAMPLE, FakeClock, FakeRunner


# ---- tail_lines ------------------------------------------------------------------------------

def test_tail_lines(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("\n".join(f"line{i}" for i in range(100)) + "\n", encoding="utf-8")
    assert files.tail_lines(p, 3) == ["line97", "line98", "line99"]
    assert files.tail_lines(p, 500)[0] == "line0"
    assert files.tail_lines(tmp_path / "missing", 5) == []
    assert files.tail_lines(p, 0) == []


def test_tail_lines_bounded_by_bytes_drops_partial_first_line(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("\n".join("x" * 50 for _ in range(1000)) + "\n", encoding="utf-8")
    got = files.tail_lines(p, 1000, max_bytes=500)
    assert 8 <= len(got) <= 10
    assert all(g == "x" * 50 for g in got)


def test_tail_lines_bad_utf8(tmp_path):
    p = tmp_path / "a.log"
    p.write_bytes(b"ok\n\xff\xfe\nend\n")
    assert files.tail_lines(p, 3)[-1] == "end"


# ---- read_status ---------------------------------------------------------------------------------

def test_read_status(tmp_path):
    p = tmp_path / "s.json"
    assert files.read_status(p) is None
    p.write_text('{"state": "FARMING", "online": true', encoding="utf-8")  # partial
    assert files.read_status(p) is None
    p.write_text("[1]", encoding="utf-8")
    assert files.read_status(p) is None
    p.write_text('{"state": "FARMING", "online": true}', encoding="utf-8")
    assert files.read_status(p) == {"state": "FARMING", "online": True}


# ---- alerts ----------------------------------------------------------------------------------------

def test_parse_alert_line_bot_format():
    a = files.parse_alert_line("2026-12-02 17:21:44,123 halt | Bot halted | stuck at X")
    assert a == {"at": "2026-12-02 17:21:44", "kind": "halt", "text": "Bot halted",
                 "detail": "stuck at X"}


def test_parse_alert_line_fleet_format():
    a = files.parse_alert_line("2026-12-02T17:00:00 fleet low_ram | Fleet stopped: RAM")
    assert a["at"] == "2026-12-02 17:00:00" and a["kind"] == "low_ram"
    assert a["text"] == "Fleet stopped: RAM" and a["detail"] == ""


@pytest.mark.parametrize("line", ["", "garbage", "2026-12-02 xx", "   "])
def test_parse_alert_line_rejects(line):
    assert files.parse_alert_line(line) is None


def test_merged_alerts_newest_first_with_source(tmp_path):
    a = tmp_path / "a.log"
    b = tmp_path / "b.log"
    a.write_text("2026-12-02 10:00:00,000 halt | one\n2026-12-02 12:00:00,000 hung | three\n",
                 encoding="utf-8")
    b.write_text("2026-12-02 11:00:00,000 disconnected | two\nnot a line\n", encoding="utf-8")
    got = files.merged_alerts([("fresh2", a), ("main", b), ("x", tmp_path / "none")], 2)
    assert [g["text"] for g in got] == ["three", "two"]
    assert [g["source"] for g in got] == ["fresh2", "main"]


# ---- latest_capture --------------------------------------------------------------------------------

def test_latest_capture_only_png_directly_inside(tmp_path):
    assert files.latest_capture(tmp_path / "none") is None
    assert files.latest_capture(tmp_path) is None
    old = tmp_path / "a.png"
    new = tmp_path / "b.png"
    old.write_bytes(b"1")
    new.write_bytes(b"2")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    (tmp_path / "c.txt").write_bytes(b"3")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "z.png").write_bytes(b"4")
    os.utime(sub / "z.png", (9000, 9000))
    assert files.latest_capture(tmp_path) == new


# ---- emu ---------------------------------------------------------------------------------------------

def test_emulator_running_uses_list2_read_only():
    r = FakeRunner(lambda argv, t: r.ok(LIST2_SAMPLE))
    assert emu.emulator_running(r, LD) == {0: False, 1: True}
    assert [c[0] for c in r.calls] == [[LD, "list2"]]


def test_emulator_running_failure_raises_fleet_error():
    r = FakeRunner(lambda argv, t: r.ok("", rc=1))
    with pytest.raises(FleetError):
        emu.emulator_running(r, LD)


# ---- preview -------------------------------------------------------------------------------------------

def test_screencap_argv_is_read_only():
    assert preview.screencap_argv("/x/adb.exe", "127.0.0.1:5559") == [
        "/x/adb.exe", "-s", "127.0.0.1:5559", "exec-out", "screencap", "-p"]


class Cap:
    def __init__(self):
        self.calls = []
        self.fail = False

    def __call__(self, i):
        self.calls.append(i)
        if self.fail:
            raise RuntimeError("boom")
        return b"png%d" % len(self.calls)


def make(min_s=15.0):
    clock = FakeClock()
    cap = Cap()
    return PreviewRig(clock, cap, preview.PreviewCache(cap, lambda png: b"jpg-" + png, clock, min_s))


class PreviewRig:
    def __init__(self, clock, cap, cache):
        self.clock, self.cap, self.cache = clock, cap, cache


def test_preview_rate_limited_per_instance():
    r = make()
    assert r.cache.get(2) == b"jpg-png1"
    assert r.cache.get(2) == b"jpg-png1"
    assert r.cap.calls == [2]
    r.clock.advance(14)
    r.cache.get(2)
    assert r.cap.calls == [2]
    assert r.cache.get(3) == b"jpg-png2"  # another instance has its own budget
    r.clock.advance(2)
    assert r.cache.get(2) == b"jpg-png3"


def test_preview_failure_returns_last_image_or_none_and_is_rate_limited():
    r = make()
    r.cap.fail = True
    assert r.cache.get(2) is None
    assert r.cache.get(2) is None
    assert r.cap.calls == [2]  # failures also wait for the interval
    r.cap.fail = False
    r.clock.advance(16)
    assert r.cache.get(2) is not None
    r.cap.fail = True
    r.clock.advance(16)
    assert r.cache.get(2) == b"jpg-png2"


def test_preview_at_most_one_capture_in_flight():
    import threading
    clock = FakeClock()
    started, release = threading.Event(), threading.Event()
    calls = []

    def slow(i):
        calls.append(i)
        started.set()
        release.wait(5)
        return b"p"

    cache = preview.PreviewCache(slow, lambda p: b"j", clock, 15.0)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("a", cache.get(2)))
    t.start()
    assert started.wait(5)
    assert cache.get(3) is None  # another request while one is in flight: no second capture
    release.set()
    t.join(5)
    assert calls == [2] and out["a"] == b"j"


def test_default_encode_downsizes_to_480x270_jpeg():
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    img = np.zeros((900, 1600, 3), np.uint8)
    ok, png = cv2.imencode(".png", img)
    jpg = preview.default_encode(png.tobytes())
    assert jpg[:2] == b"\xff\xd8"
    out = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    assert out.shape[:2] == (270, 480)
    with pytest.raises(ValueError):
        preview.default_encode(b"not a png")
