"""Fleet errors. FleetError carries a `kind` and a FIXED message: it never contains an executable
path, a command line, command output or a config path (those can name the user's folders)."""
from __future__ import annotations

MESSAGES = {
    "not_allowed": "instance index is not allowed for the fleet",
    "ldconsole_failed": "ldconsole command failed",
    "ldconsole_timeout": "ldconsole command timed out",
    "adb_failed": "adb command failed",
    "adb_timeout": "adb command timed out",
    "boot_timeout": "emulator did not finish booting in time",
    "exe_missing": "required executable was not found",
    "bad_output": "unexpected output from ldconsole",
    "create_failed": "instance was not created as expected",
    "ram_unavailable": "free RAM cannot be read",
    "fleet_busy": "a fleet instance is already running",
    "profile_locked": "the instance profile was already chosen and cannot change",
    "profile_invalid": "the stored instance profile is invalid",
}


class FleetError(RuntimeError):
    def __init__(self, kind: str):
        super().__init__(MESSAGES.get(kind, "fleet error"))
        self.kind = kind


class FleetConfigError(ValueError):
    """The fleet config file is invalid; the message names the key (never a path)."""
