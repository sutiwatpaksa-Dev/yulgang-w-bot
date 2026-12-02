"""Shared fakes for the control panel tests (no test functions here)."""
from __future__ import annotations

from pathlib import Path

import yaml

from bot.control.config import OPT_IN_PHRASE, load_control_config
from tests.test_fleet_common import BASE_BOT

PHRASE = OPT_IN_PHRASE


def make_control_cfg(root: Path, indexes=(2,), **over):
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "bot.yaml").write_text(BASE_BOT, encoding="utf-8")
    d = {"machine_id": "pc1",
         "instances": [{"index": i, "label": f"inst{i}", "bot_config": "config/bot.yaml"}
                       for i in indexes]}
    if 0 in indexes:
        d["main_account_opt_in"] = PHRASE
    d.update(over)
    p = root / "control.yaml"
    p.write_text(yaml.safe_dump(d), encoding="utf-8")
    return load_control_config(p, repo_root=root)


class FakeOrch:
    """Stands in for FleetOrchestrator in the service and CLI tests."""

    def __init__(self, indexes, states=None):
        self.aborted = None
        self.rows = {i: {"index": i, "state": (states or {}).get(i, "idle"), "exp_per_min": None,
                         "uptime_s": 0, "restarts": 0, "last_alert": None, "last_exit": None,
                         "mode": None} for i in indexes}
        self.calls = []
        self.adopted = []
        self.served = None
        self.on_serve = None

    def snapshot(self):
        return [dict(r) for _, r in sorted(self.rows.items())]

    def request_start(self, i, mode=None):
        self.calls.append(("start", i, mode))
        self.rows[i]["state"] = "queued"
        self.rows[i]["mode"] = mode
        return True

    def request_stop_instance(self, i):
        self.calls.append(("stop", i))
        if self.rows[i]["state"] in ("running", "hung", "queued"):
            self.rows[i]["state"] = "stopping"
            return True
        return False

    def request_restart(self, i):
        self.calls.append(("restart", i))
        return True

    def clear_abort(self):
        self.calls.append(("clear_abort",))
        self.aborted = None

    def adopt(self, i, proc):
        self.adopted.append((i, proc))
        self.rows[i]["state"] = "running"

    def serve(self, should_stop, drain=lambda: None):
        """One drain, then the test hook (it may call the live server or raise a signal)."""
        self.served = should_stop
        drain()
        if self.on_serve is not None:
            self.on_serve(should_stop)
        drain()
        return 0
