"""Subprocess runner for ldconsole / adb / powershell: same shape as bot.driver.adb (argv list,
explicit timeout, RunResult) but without importing that module, which pulls in cv2 and numpy.
Never a shell string."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Callable

from bot.fleet.errors import FleetError


class CommandTimeout(Exception):
    """A subprocess exceeded its timeout."""


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: bytes
    stderr: bytes


Runner = Callable[[list, float], RunResult]


def default_runner(argv: list, timeout: float) -> RunResult:
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=flags,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise CommandTimeout("timeout") from e
    except (FileNotFoundError, PermissionError) as e:
        raise FleetError("exe_missing") from e
    return RunResult(p.returncode, p.stdout, p.stderr)


def default_popen(argv: list, cwd: str | None = None):
    """The real Popen factory of the orchestrator: no shell, no inherited stdin, output is in the
    per-instance log files (the bot writes its own logs)."""
    flags = 0x08000000 if os.name == "nt" else 0
    return subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=flags)
