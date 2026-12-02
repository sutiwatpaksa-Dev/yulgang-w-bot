"""Calibration (explicit `python -m bot.fleet calibrate` only): start the fleet's instances one by
one, start the game in each, and record how much free RAM every instance costs. The result goes to
runtime/fleet/calibration.json and is used when `max_parallel: auto`.

It refuses to run when any fleet instance is already running, and quits what it started, also on
failure. Index 0 is never touched (the manager guards it).
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Callable

from bot.fleet.errors import FleetError
from bot.fleet.instance_cfg import FleetConfig

CALIBRATE_STEPS = 3
SETTLE_S = 90.0  # let the emulator and the game load before reading free RAM


def calibrate(cfg: FleetConfig, manager, free_ram: Callable[[], int | None],
              sleep: Callable[[float], None], settle_s: float = SETTLE_S) -> dict:
    ids = list(cfg.active[:CALIBRATE_STEPS])
    running = {i.index for i in manager.list() if i.running}
    if running & set(cfg.instances):
        raise FleetError("fleet_busy")
    before = free_ram()
    if before is None:
        raise FleetError("ram_unavailable")
    launched: list = []
    measurements = []
    try:
        for n, i in enumerate(ids, start=1):
            manager.launch(i)
            launched.append(i)
            manager.wait_boot(i, cfg.boot_timeout_s)
            manager.start_game(i, cfg.package)
            sleep(settle_s)
            free = free_ram()
            if free is None:
                raise FleetError("ram_unavailable")
            measurements.append({"n": n, "free_mb": free})
    finally:
        for i in reversed(launched):
            try:
                manager.quit(i)
            except FleetError:
                pass
    last = measurements[-1]
    per = max(1, (before - last["free_mb"]) // last["n"])
    usable = max(0, before - cfg.min_free_ram_mb)
    result = {"measured_at": datetime.now().isoformat(timespec="seconds"),
              "free_before_mb": before, "measurements": measurements,
              "per_instance_mb": per,
              "max_parallel": max(1, min(usable // per, len(cfg.active)))}
    path = cfg.paths.calibration
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(result), encoding="utf-8")
    os.replace(tmp, path)
    return result
