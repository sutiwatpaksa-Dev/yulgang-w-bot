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


@pytest.fixture(autouse=True)
def no_real_git(monkeypatch):
    """The run log asks git for the commit at start; tests never spawn it."""
    try:
        import bot.runrecorder  # noqa: F401
    except ImportError:
        return
    monkeypatch.setattr("bot.runrecorder.git_commit", lambda *a, **k: "testcommit")


@pytest.fixture(autouse=True)
def _no_class_read_outside_its_own_tests(request, monkeypatch):
    """D58: the one-off "open the character page" taps would shift the timing tests of every other
    farming behaviour; only tests/test_char_page.py exercises them."""
    if request.module.__name__.endswith("test_char_page"):
        return
    from bot.states.policy import Policy
    monkeypatch.setattr(Policy, "_maybe_read_class", lambda self, now: [])
