"""tools/box_ready.py: read-only "is this PC ready for a box-phone run" report (fakes only)."""
import sys
from pathlib import Path

from bot.fleet.proc import RunResult

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import box_ready  # noqa: E402
from tests.test_control_common import make_control_cfg  # noqa: E402


class FakeRun:
    def __init__(self, behind=0, ahead=0, dirty="", adb="List of devices attached\n", ld=""):
        self.calls = []
        self.out = {"rev-list": f"{ahead}\t{behind}\n", "status": dirty, "devices": adb, "list2": ld}

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        for key in ("rev-list", "status", "devices", "list2"):
            if key in argv:
                return RunResult(0, self.out[key].encode(), b"")
        return RunResult(0, b"", b"")   # fetch etc.


def levels(items):
    return [i.level for i in items]


def cfg_with_serial(tmp_path, serial="RFCN1"):
    return make_control_cfg(tmp_path, indexes=(10,), instances=[
        {"index": 10, "label": "box10", "bot_config": "config/bot.yaml", "adb_serial": serial}])


def test_all_good(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    run = FakeRun(adb="List of devices attached\nRFCN1\tdevice\n")
    items = box_ready.check_ready(cfg, run, panel_up=lambda port: False)
    assert "FAIL" not in levels(items) and "WARN" not in levels(items)


def test_behind_main_is_a_warning(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    run = FakeRun(behind=3, adb="List of devices attached\nRFCN1\tdevice\n")
    items = box_ready.check_ready(cfg, run, panel_up=lambda port: False)
    assert any(i.level == "WARN" and "3" in i.text for i in items)


def test_registered_phone_missing_or_unauthorized_is_a_failure(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    miss = box_ready.check_ready(cfg, FakeRun(), panel_up=lambda p: False)
    assert any(i.level == "FAIL" and "box10" in i.text for i in miss)
    unauth = box_ready.check_ready(cfg, FakeRun(adb="List of devices attached\nRFCN1\tunauthorized\n"),
                                   panel_up=lambda p: False)
    assert any(i.level == "FAIL" and "unauthorized" in i.text for i in unauth)


def test_unregistered_device_is_info_only(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    run = FakeRun(adb="List of devices attached\nRFCN1\tdevice\nOTHER\tdevice\n")
    items = box_ready.check_ready(cfg, run, panel_up=lambda p: False)
    assert any(i.level == "INFO" and "OTHER" in i.text for i in items)
    assert "FAIL" not in levels(items)


def test_running_panel_reminds_to_restart_after_a_pull(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    run = FakeRun(behind=2, adb="List of devices attached\nRFCN1\tdevice\n")
    items = box_ready.check_ready(cfg, run, panel_up=lambda p: True)
    assert any("restart" in i.text.lower() for i in items)


def test_dirty_tracked_files_warn(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    run = FakeRun(dirty=" M bot/x.py\n", adb="List of devices attached\nRFCN1\tdevice\n")
    items = box_ready.check_ready(cfg, run, panel_up=lambda p: False)
    assert any(i.level == "WARN" and "1" in i.text for i in items)


def test_only_read_commands_are_run(tmp_path):
    cfg = cfg_with_serial(tmp_path)
    run = FakeRun(adb="List of devices attached\nRFCN1\tdevice\n")
    box_ready.check_ready(cfg, run, panel_up=lambda p: False)
    for argv in run.calls:
        assert argv[0] == "git" or argv[1:2] == ["devices"], argv
        assert not any(v in argv for v in ("shell", "input", "install", "push", "pull", "reset", "checkout"))


def test_exit_code():
    from box_ready import Item
    assert box_ready.exit_code([Item("OK", "a")]) == 0
    assert box_ready.exit_code([Item("WARN", "a")]) == 1
    assert box_ready.exit_code([Item("WARN", "a"), Item("FAIL", "b")]) == 2
