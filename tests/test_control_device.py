"""Control panel with physical devices (box phones): instances that carry an `adb_serial`."""
import pytest
import yaml

from bot.control.config import load_control_config
from bot.control.emu import devices_online, instance_online
from bot.fleet.errors import FleetConfigError
from bot.fleet.proc import RunResult

SER_A = "R58M12ABCDE"
SER_B = "192.168.1.50:5555"


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def bot_yaml(tmp_path, name="dev.yaml", extra=""):
    return write(tmp_path / name, f"adb_path: 'adb'\nmode: quest\n{extra}")


def control(tmp_path, instances, extra=""):
    return write(tmp_path / "control.yaml",
                 f"machine_id: pc-box\nport: 8765\n{extra}\ninstances:\n{instances}")


def two_devices(tmp_path):
    b = bot_yaml(tmp_path)
    return control(tmp_path, f"""
  - index: 2
    label: box01
    bot_config: {b.name}
    adb_serial: '{SER_A}'
  - index: 3
    label: box02
    bot_config: {b.name}
    adb_serial: '{SER_B}'
""")


# ---- config -----------------------------------------------------------------------------------

def test_device_instances_load_and_know_their_serials(tmp_path):
    cfg = load_control_config(two_devices(tmp_path), repo_root=tmp_path)
    assert [s.adb_serial for s in cfg.specs] == [SER_A, SER_B]
    assert cfg.serial(2) == SER_A and cfg.serial(3) == SER_B
    assert cfg.adb_path == "adb"            # taken from the bot config: no LDPlayer needed


def test_an_emulator_instance_keeps_the_computed_local_serial(tmp_path):
    b = write(tmp_path / "emu.yaml", "ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'\nmode: quest\n")
    cfg = load_control_config(
        control(tmp_path, f"  - index: 2\n    label: fresh2\n    bot_config: {b.name}\n"),
        repo_root=tmp_path)
    assert cfg.spec(2).adb_serial == "" and cfg.serial(2) == "127.0.0.1:5559"


def test_render_writes_the_serial_and_does_not_force_a_local_port(tmp_path):
    cfg = load_control_config(two_devices(tmp_path), repo_root=tmp_path)
    out = yaml.safe_load(cfg.render(2).read_text(encoding="utf-8"))
    assert out["adb_serial"] == SER_A and out["mode"] == "quest"
    assert "adb_port" not in out


@pytest.mark.parametrize("bad", ["''", "'has space'"])
def test_a_bad_serial_is_a_config_error_without_a_path(tmp_path, bad):
    b = bot_yaml(tmp_path)
    p = control(tmp_path,
                f"  - index: 2\n    label: box01\n    bot_config: {b.name}\n    adb_serial: {bad}\n")
    with pytest.raises(FleetConfigError, match="adb_serial") as e:
        load_control_config(p, repo_root=tmp_path)
    assert str(tmp_path) not in str(e.value)


def test_two_instances_cannot_share_a_serial(tmp_path):
    b = bot_yaml(tmp_path)
    p = control(tmp_path, f"""
  - index: 2
    label: box01
    bot_config: {b.name}
    adb_serial: '{SER_A}'
  - index: 3
    label: box02
    bot_config: {b.name}
    adb_serial: '{SER_A}'
""")
    with pytest.raises(FleetConfigError, match="duplicate adb_serial"):
        load_control_config(p, repo_root=tmp_path)


# ---- which instances are online ----------------------------------------------------------------

ADB_DEVICES = (b"List of devices attached\n"
               + SER_A.encode() + b"\tdevice\n"
               + SER_B.encode() + b"\toffline\n"
               + b"X999\tunauthorized\n\n")


def test_devices_online_lists_only_ready_devices():
    seen = []

    def runner(argv, timeout):
        seen.append(argv)
        return RunResult(0, ADB_DEVICES, b"")
    assert devices_online(runner, "adb") == {SER_A}
    assert seen == [["adb", "devices"]]               # read-only


def test_instance_online_combines_adb_devices_and_ldconsole(tmp_path):
    cfg = load_control_config(two_devices(tmp_path), repo_root=tmp_path)
    calls = []

    def runner(argv, timeout):
        calls.append(argv)
        return RunResult(0, ADB_DEVICES, b"")
    assert instance_online(cfg, runner) == {2: True, 3: False}
    assert all("ldconsole" not in a[0] for a in calls)    # device-only config never needs LDPlayer


def test_instance_online_for_a_mixed_config_reads_both(tmp_path):
    emu = write(tmp_path / "emu.yaml", "ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'\nmode: quest\n")
    dev = bot_yaml(tmp_path)
    p = control(tmp_path, f"""
  - index: 2
    label: fresh2
    bot_config: {emu.name}
  - index: 4
    label: box01
    bot_config: {dev.name}
    adb_serial: '{SER_A}'
""")
    cfg = load_control_config(p, repo_root=tmp_path)

    def runner(argv, timeout):
        if argv[-1] == "list2":
            return RunResult(0, b"2,fresh2,1,1,1,1,1,1600,900,240\n", b"")
        return RunResult(0, ADB_DEVICES, b"")
    assert instance_online(cfg, runner) == {2: True, 4: True}
