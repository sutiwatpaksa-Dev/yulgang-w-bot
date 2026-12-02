"""Free physical RAM of the Windows host (the emulators run there), read through PowerShell."""
from __future__ import annotations

import os

from bot.fleet.proc import default_runner

WSL_PS_PATH = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
PS_TIMEOUT_S = 20.0
_COMMAND = "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"


def read_free_ram_mb(runner=default_runner, ps_path: str | None = None) -> int | None:
    """Free RAM in MB, or None when it cannot be read (the caller then disables the RAM abort)."""
    ps = ps_path or (WSL_PS_PATH if os.path.exists(WSL_PS_PATH) else "powershell.exe")
    argv = [ps, "-NoProfile", "-NonInteractive", "-Command", _COMMAND]
    try:
        r = runner(argv, PS_TIMEOUT_S)
        if r.returncode != 0:
            return None
        kb = int(r.stdout.decode("utf-8", "replace").strip().splitlines()[0].strip())
    except Exception:  # timeout, missing exe, empty or odd output: never a crash
        return None
    return kb // 1024 if kb > 0 else None
