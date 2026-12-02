"""InstanceManager: ldconsole/adb wrapper. Only fakes: no real LDPlayer, no real adb."""
import random

import pytest

from bot.fleet.errors import FleetError
from bot.fleet.manager import Instance, InstanceManager, parse_list2
from bot.fleet.proc import CommandTimeout
from tests.test_fleet_common import ADB, LD, LIST2_SAMPLE, FakeClock, FakeRunner

ALLOWED = (1, 2, 3)


def make(runner=None, clock=None, allowed=ALLOWED):
    clock = clock or FakeClock()
    runner = runner or FakeRunner()
    mgr = InstanceManager(runner, LD, ADB, clock.sleep, clock, allowed=allowed)
    return mgr, runner, clock


# ---- list2 parsing --------------------------------------------------------------------------

def test_parse_list2_sample():
    got = parse_list2(LIST2_SAMPLE)
    assert got == [Instance(0, "LDPlayer", False, -1, 1600, 900, 240),
                   Instance(1, "pilot1", True, 1234, 1600, 900, 240)]


@pytest.mark.parametrize("name", ["a,b", "my phone", "ทดสอบ", "x,,y,", "  spaced  ", "9,9,9,9"])
def test_parse_list2_odd_names(name):
    got = parse_list2(f"3,{name},0,0,0,-1,-1,1600,900,240")
    assert len(got) == 1 and got[0].index == 3 and got[0].name == name
    assert (got[0].width, got[0].height, got[0].dpi) == (1600, 900, 240)


@pytest.mark.parametrize("text", ["", "\n\n", "   ", "garbage", "a,b,c", "x,y,0,0,0,-1,-1,1,2,3",
                                  "1,only,three", ",,,,,,,,,"])
def test_parse_list2_empty_or_garbage(text):
    assert parse_list2(text) == []


def test_parse_list2_skips_garbage_lines_keeps_good_ones():
    text = "junk\n0,LDPlayer,0,0,0,-1,-1,1600,900,240\n\nmore junk,,\n2,two,0,0,1,7,8,1280,720,160\n"
    assert [i.index for i in parse_list2(text)] == [0, 2]


def test_parse_list2_negative_index_is_garbage():
    assert parse_list2("-1,x,0,0,0,-1,-1,1600,900,240") == []


def test_list_uses_runner_and_decodes_bytes():
    runner = FakeRunner(lambda argv, t: FakeRunner().ok(LIST2_SAMPLE))
    mgr, _, _ = make(runner)
    assert [i.index for i in mgr.list()] == [0, 1]
    assert runner.calls[0][0] == [LD, "list2"]


def test_list_works_for_any_index_it_is_read_only():
    runner = FakeRunner(lambda argv, t: FakeRunner().ok(LIST2_SAMPLE))
    mgr, _, _ = make(runner, allowed=(5,))
    assert len(mgr.list()) == 2


# ---- argv shapes ------------------------------------------------------------------------------

def test_commands_are_exact_argv_lists():
    mgr, runner, _ = make()
    mgr.copy("yg1", 0)
    mgr.add("yg9")
    mgr.modify(1, 2, 2048, (1600, 900, 240))
    mgr.launch(1)
    mgr.quit(1)
    runner.handler = lambda argv, t: runner.ok("running")
    assert mgr.is_running(1) is True
    argvs = [c[0] for c in runner.calls]
    assert argvs == [
        [LD, "copy", "--name", "yg1", "--from", "0"],
        [LD, "add", "--name", "yg9"],
        [LD, "modify", "--index", "1", "--cpu", "2", "--memory", "2048", "--resolution",
         "1600,900,240"],
        [LD, "launch", "--index", "1"],
        [LD, "quit", "--index", "1"],
        [LD, "isrunning", "--index", "1"],
    ]


def test_no_shell_strings_anywhere():
    def handler(argv, t):
        if argv[:2] == [ADB, "-s"] and "getprop" in argv:
            return runner.ok("1")
        if "isrunning" in argv:
            return runner.ok("running")
        return runner.ok("")

    runner = FakeRunner(handler)
    mgr, _, _ = make(runner)
    mgr.copy("a b; rm -rf /", 0)  # hostile name stays ONE argv element
    mgr.add("x y")
    mgr.modify(2, 1, 512, (1280, 720, 160))
    mgr.launch(2)
    mgr.is_running(2)
    mgr.boot_ready(2)
    mgr.wait_boot(2, 30)
    mgr.start_game(2, "com.efun.aerxjhw.sea.ld")
    mgr.quit(2)
    assert runner.calls
    for argv, timeout in runner.calls:
        assert isinstance(argv, list) and all(isinstance(a, str) for a in argv)
        assert isinstance(timeout, (int, float)) and timeout > 0
    assert ["a b; rm -rf /"] == [a for a in runner.calls[0][0] if "rm" in a]


def test_serial_formula():
    mgr, _, _ = make()
    assert [mgr.serial(i) for i in ALLOWED] == ["127.0.0.1:5557", "127.0.0.1:5559",
                                                "127.0.0.1:5561"]


# ---- failures ---------------------------------------------------------------------------------

def test_timeout_raises_fleet_error_with_fixed_message():
    def boom(argv, t):
        raise CommandTimeout("timeout /secret/path/ldconsole.exe")

    mgr, _, _ = make(FakeRunner(boom))
    with pytest.raises(FleetError) as e:
        mgr.launch(1)
    assert e.value.kind == "ldconsole_timeout"
    assert "secret" not in str(e.value) and LD not in str(e.value)


def test_adb_timeout_kind():
    def boom(argv, t):
        raise CommandTimeout("x")

    mgr, _, _ = make(FakeRunner(boom))
    with pytest.raises(FleetError) as e:
        mgr.start_game(1, "pkg")
    assert e.value.kind == "adb_timeout"


def test_nonzero_exit_raises_without_leaking_output():
    runner = FakeRunner(lambda argv, t: FakeRunner().ok("", rc=1, err="C:\\secret\\path failed"))
    mgr, _, _ = make(runner)
    with pytest.raises(FleetError) as e:
        mgr.launch(1)
    assert e.value.kind == "ldconsole_failed"
    assert "secret" not in str(e.value)


def test_is_running_rejects_unknown_output():
    runner = FakeRunner(lambda argv, t: FakeRunner().ok("wat"))
    mgr, _, _ = make(runner)
    with pytest.raises(FleetError) as e:
        mgr.is_running(1)
    assert e.value.kind == "bad_output"


def test_is_running_stop_is_false():
    runner = FakeRunner(lambda argv, t: FakeRunner().ok("stop\r\n"))
    mgr, _, _ = make(runner)
    assert mgr.is_running(1) is False


# ---- boot -------------------------------------------------------------------------------------

def _boot_runner(ready_after: int):
    state = {"n": 0}
    r = FakeRunner()

    def handler(argv, t):
        if "isrunning" in argv:
            return r.ok("running")
        if "connect" in argv:
            return r.ok("connected to 127.0.0.1:5557")
        if "getprop" in argv:
            state["n"] += 1
            return r.ok("1\r\n" if state["n"] > ready_after else "\r\n")
        return r.ok("")

    r.handler = handler
    return r


def test_wait_boot_success_does_connect_then_getprop():
    runner = _boot_runner(ready_after=2)
    mgr, _, clock = make(runner)
    mgr.wait_boot(1, timeout=60)
    argvs = [c[0] for c in runner.calls]
    assert [ADB, "connect", "127.0.0.1:5557"] in argvs
    assert [ADB, "-s", "127.0.0.1:5557", "shell", "getprop", "sys.boot_completed"] in argvs
    first_connect = argvs.index([ADB, "connect", "127.0.0.1:5557"])
    first_prop = argvs.index([ADB, "-s", "127.0.0.1:5557", "shell", "getprop",
                              "sys.boot_completed"])
    assert first_connect < first_prop
    assert clock.sleeps  # polled with sleeps in between


def test_wait_boot_times_out():
    runner = _boot_runner(ready_after=10 ** 9)
    mgr, _, clock = make(runner)
    with pytest.raises(FleetError) as e:
        mgr.wait_boot(1, timeout=30)
    assert e.value.kind == "boot_timeout"
    assert clock.now - 1000.0 >= 30


def test_wait_boot_never_running_times_out():
    runner = FakeRunner(lambda argv, t: FakeRunner().ok("stop"))
    mgr, _, _ = make(runner)
    with pytest.raises(FleetError):
        mgr.wait_boot(1, timeout=10)
    assert not any("getprop" in c[0] for c in runner.calls)


def test_wait_boot_adb_timeouts_are_retried_until_deadline():
    r = FakeRunner()

    def handler(argv, t):
        if "isrunning" in argv:
            return r.ok("running")
        raise CommandTimeout("x")

    r.handler = handler
    mgr, _, _ = make(r)
    with pytest.raises(FleetError) as e:
        mgr.wait_boot(1, timeout=20)
    assert e.value.kind == "boot_timeout"


def test_boot_ready_single_probe():
    runner = _boot_runner(ready_after=0)
    mgr, _, _ = make(runner)
    assert mgr.boot_ready(1) is True


# ---- refusal of index 0 / unlisted ----------------------------------------------------------

GUARDED = [
    lambda m, i: m.modify(i, 2, 2048, (1600, 900, 240)),
    lambda m, i: m.launch(i),
    lambda m, i: m.quit(i),
    lambda m, i: m.is_running(i),
    lambda m, i: m.serial(i),
    lambda m, i: m.wait_boot(i, 5),
    lambda m, i: m.boot_ready(i),
    lambda m, i: m.start_game(i, "pkg"),
]


@pytest.mark.parametrize("fn", range(len(GUARDED)))
def test_index_zero_is_always_refused_even_if_listed(fn):
    runner = FakeRunner()
    mgr, _, _ = make(runner, allowed=(0, 1, 2))
    with pytest.raises(FleetError) as e:
        GUARDED[fn](mgr, 0)
    assert e.value.kind == "not_allowed"
    assert runner.calls == []


@pytest.mark.parametrize("fn", range(len(GUARDED)))
def test_unlisted_index_refused_property(fn):
    rng = random.Random(1234 + fn)
    for _ in range(200):
        i = rng.choice([rng.randint(-50, 200), rng.randint(4, 70), 0])
        if i in ALLOWED:
            continue
        runner = FakeRunner()
        mgr, _, _ = make(runner)
        with pytest.raises(FleetError) as e:
            GUARDED[fn](mgr, i)
        assert e.value.kind == "not_allowed"
        assert runner.calls == []


def test_non_int_index_refused():
    mgr, runner, _ = make()
    for bad in ("1", 1.0, None, True):
        with pytest.raises(FleetError):
            mgr.launch(bad)
    assert runner.calls == []
