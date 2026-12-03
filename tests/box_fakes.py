"""Fakes for the box-phone readiness kit tests (tools/box_probe.py): a fake adb runner and a per-thread clock.

No real adb, device or network. Serials here are obvious placeholders.
"""
from __future__ import annotations

import importlib.util
import struct
import sys
import threading
import zlib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_tool(name: str):
    """Import tools/<name>.py by path (tools/ is not a package)."""
    key = f"_tool_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def png_bytes(w: int, h: int, pad: int = 64) -> bytes:
    """A PNG signature + IHDR (+ filler). Enough for header parsing; not a decodable image."""
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return b"\x89PNG\r\n\x1a\n" + chunk + b"\0" * pad


class FakeClock:
    """perf_counter-like clock with one independent time line per thread."""

    def __init__(self):
        self._local = threading.local()

    def now(self) -> float:
        return getattr(self._local, "t", 0.0)

    def advance(self, seconds: float) -> None:
        self._local.t = self.now() + seconds

    __call__ = now


@dataclass
class FakeDevice:
    state: str = "device"
    model: str = "SM-TEST1"
    brand: str = "testbrand"
    release: str = "13"
    sdk: str = "33"
    abi: str = "arm64-v8a"
    abilist: str = "arm64-v8a,armeabi-v7a,armeabi"
    physical: str = "1080x2400"
    override: str | None = "1600x900"
    density_physical: int = 480
    density_override: int | None = 240
    packages: tuple = ("com.android.settings", "com.efun.aerxjhw.sea.ld")
    activities: dict = field(default_factory=lambda: {
        "com.efun.aerxjhw.sea.ld": "com.efun.aerxjhw.sea.ld/com.efun.lqs.android.MainActivity"})
    level: int = 87
    status: int = 3          # discharging
    temp_tenths: int = 310
    usb_powered: bool = True
    stay_on: str = "2"       # settings get global stay_on_while_plugged_in
    screen_off: str = "1800000"
    focus: str = "Window{abc u0 com.efun.aerxjhw.sea.ld/com.efun.lqs.android.MainActivity}"
    screencap_size: tuple = (1600, 900)
    screencap_ms: float = 0.4
    # per-capture results by call number (1-based); "fail" | "garbage" | "timeout"; default ok
    screencap_script: dict = field(default_factory=dict)
    # fail every capture numbered above this (the sequential series comes first, then the parallel test)
    fail_after: int | None = None
    prop_timeout: bool = False
    raw_supported: bool = True   # `exec-out screencap` (no -p): raw RGBA with a 16-byte header
    raw_ms: float = 0.2
    raw_header: int = 16


class FakeAdb:
    """Callable runner(argv, timeout) -> RunResult-like. Records every argv."""

    def __init__(self, mod, devices: dict, clock: FakeClock | None = None, adb_ok: bool = True):
        self.mod = mod
        self.devices = devices
        self.clock = clock or FakeClock()
        self.calls: list = []
        self.adb_ok = adb_ok
        self._cap_count: dict = {}
        self._lock = threading.Lock()

    def _res(self, out: str | bytes = b"", rc: int = 0, err: str = ""):
        if isinstance(out, str):
            out = out.encode()
        return self.mod.RunResult(rc, out, err.encode())

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        if not self.adb_ok:
            raise self.mod.AdbNotFound(argv[0])
        a = list(argv[1:])
        if a == ["version"]:
            return self._res("Android Debug Bridge version 1.0.41\nVersion 34.0.5-fake\n")
        if a == ["devices"]:
            lines = ["List of devices attached"] + [f"{s}\t{d.state}" for s, d in self.devices.items()]
            return self._res("\n".join(lines) + "\n\n")
        assert a[0] == "-s", a
        serial, rest = a[1], a[2:]
        d = self.devices[serial]
        if d.state != "device":
            return self._res("", 1, f"error: device '{serial}' {d.state}")
        if rest == ["exec-out", "screencap"]:
            return self._screencap_raw(d)
        if rest[:2] == ["exec-out", "screencap"]:
            return self._screencap(serial, d)
        assert rest[0] == "shell", rest
        cmd = rest[1:]
        if cmd[0] == "getprop":
            if d.prop_timeout:
                raise self.mod.CommandTimeout("timeout")
            key = cmd[1]
            val = {"ro.product.model": d.model, "ro.product.brand": d.brand,
                   "ro.build.version.release": d.release, "ro.build.version.sdk": d.sdk,
                   "ro.product.cpu.abi": d.abi, "ro.product.cpu.abilist": d.abilist}.get(key, "")
            return self._res(val + "\n")
        if cmd[:2] == ["wm", "size"]:
            out = f"Physical size: {d.physical}\n"
            if d.override:
                out += f"Override size: {d.override}\n"
            return self._res(out)
        if cmd[:2] == ["wm", "density"]:
            out = f"Physical density: {d.density_physical}\n"
            if d.density_override:
                out += f"Override density: {d.density_override}\n"
            return self._res(out)
        if cmd[:3] == ["pm", "list", "packages"]:
            return self._res("".join(f"package:{p}\n" for p in d.packages))
        if cmd[:3] == ["cmd", "package", "resolve-activity"]:
            pkg = cmd[-1]
            comp = d.activities.get(pkg)
            if comp is None:
                return self._res("No activity found\n")
            return self._res("priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=false\n"
                             f"{comp}\n")
        if cmd[:2] == ["dumpsys", "battery"]:
            return self._res(
                "Current Battery Service state:\n  AC powered: false\n"
                f"  USB powered: {'true' if d.usb_powered else 'false'}\n  Wireless powered: false\n"
                f"  status: {d.status}\n  health: 2\n  present: true\n  level: {d.level}\n"
                f"  scale: 100\n  voltage: 4100\n  temperature: {d.temp_tenths}\n")
        if cmd[:2] == ["dumpsys", "window"]:
            return self._res(f"  mCurrentFocus={d.focus}\n  mFocusedApp=ActivityRecord{{x}}\n")
        if cmd[:3] == ["settings", "get", "global"]:
            return self._res(d.stay_on + "\n")
        if cmd[:3] == ["settings", "get", "system"]:
            return self._res(d.screen_off + "\n")
        raise AssertionError(f"unexpected fake command {argv}")

    def _screencap_raw(self, d):
        import struct
        self.clock.advance(d.raw_ms)
        if not d.raw_supported:
            return self._res(b"", 1, "error: unsupported")
        w, h = d.screencap_size
        head = struct.pack("<III", w, h, 1) + (b"\x00\x00\x00\x00" if d.raw_header == 16 else b"")
        return self._res(head + bytes(w * h * 4))

    def _screencap(self, serial, d):
        with self._lock:
            n = self._cap_count[serial] = self._cap_count.get(serial, 0) + 1
        try:
            how = d.screencap_script.get(n, "ok")
            if d.fail_after is not None and n > d.fail_after:
                how = "fail"
            self.clock.advance(d.screencap_ms)
            if how == "timeout":
                raise self.mod.CommandTimeout("timeout")
            if how == "fail":
                return self._res(b"", 1, "error: closed")
            if how == "garbage":
                return self._res(b"not a png at all")
            w, h = d.screencap_size
            return self._res(png_bytes(w, h))
        finally:
            pass
