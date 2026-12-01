"""Test-wide safety net: no test may start a real PowerShell toast / sound (D31).

`bot.notify.default_run` is what the real notification channels call; here it is replaced by a
recorder that never executes anything. Tests that want to look at the calls ask for `fake_run`."""
import subprocess

import pytest


class FakeRun:
    """Stands in for subprocess.run: records every call, answers `wslpath -w` with a fake path."""

    def __init__(self):
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((list(args), kwargs))
        out = "C:\\fake\\notify_toast.ps1\n" if list(args)[:1] == ["wslpath"] else ""
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


@pytest.fixture(autouse=True)
def fake_run(monkeypatch):
    run = FakeRun()
    try:
        import bot.notify  # noqa: F401
    except ImportError:  # the module does not exist yet (red phase)
        return run
    monkeypatch.setattr("bot.notify.default_run", run)
    return run
