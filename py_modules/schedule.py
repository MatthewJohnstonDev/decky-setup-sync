"""Local scheduling policy. All persisted deadlines are Unix seconds, including across suspend."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULTS = {
    "enabled": False,
    "trigger": "schedule",
    "interval_hours": 24,
    "power_only": True,
    "changes_only": True,
    "notify_success": False,
    "notify_failure": True,
}


def preferences(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return DEFAULTS.copy()
    result = DEFAULTS.copy()
    for key, default in DEFAULTS.items():
        value = raw.get(key, default)
        if (type(value) is not type(default)
                or (key == "interval_hours" and value not in (6, 12, 24, 168))
                or (key == "trigger" and value not in ("schedule", "qam", "both"))):
            return DEFAULTS.copy()  # Invalid settings must never opt a device in.
        result[key] = value
    return result


def scheduled_check(cfg: dict[str, Any]) -> int:
    state = cfg["backup_state"]
    try:
        last = int(datetime.fromisoformat(cfg["last_pushed_at"]).timestamp())
    except (TypeError, ValueError, OverflowError, OSError):
        last = 0
    last = max(last, state.get("checked_at", 0))
    return last + cfg["automatic"]["interval_hours"] * 3600 if last else 0


def next_check(cfg: dict[str, Any]) -> int | None:
    state = cfg["backup_state"]
    if state.get("qam_requested"):
        return state.get("retry_at", 0)
    if cfg["automatic"]["trigger"] == "qam":
        return None  # No timer until an actual close, including on startup.
    return max(scheduled_check(cfg), state.get("retry_at", 0))


def external_power(root: Path = Path("/sys/class/power_supply")) -> bool:
    """Accept AC even when a charge limit has stopped the battery charging."""
    try:
        battery = False
        for supply in root.iterdir():
            if (supply / "scope").exists() and (supply / "scope").read_text().strip() == "Device":
                continue  # Peripheral batteries do not power the system.
            if (supply / "type").read_text().strip() == "Battery":
                battery = True
                if (supply / "status").read_text().strip() == "Charging":
                    return True
            elif (supply / "online").exists() and (supply / "online").read_text().strip() == "1":
                return True
        return not battery  # Desktops may expose no power supplies at all.
    except OSError:
        return False


class BackupDeferred(Exception):
    """An actionable, safe-to-display reason for leaving the vault untouched."""

    def __init__(self, message: str, *, review: bool = False, missing: list[str] | None = None):
        super().__init__(message)
        # A manual backup would replace something in the vault, so ask before running one.
        self.review = review
        # Keep folder names out of notifications. Only the local review UI needs them.
        self.missing = missing or []
