from __future__ import annotations

from typing import Any

from .portable import choices
from .config import hardware_sensitive, valid_store_artifact


def _compute_settings_file_diff(
    local_hashes: dict[str, str],
    remote_hashes: dict[str, str],
) -> dict[str, Any]:
    local_keys = set(local_hashes.keys())
    remote_keys = set(remote_hashes.keys())

    added = sorted(remote_keys - local_keys)
    removed = sorted(local_keys - remote_keys)
    modified = sorted(k for k in (local_keys & remote_keys) if local_hashes[k] != remote_hashes[k])
    differs = bool(added or modified or removed)
    return {
        "differs": differs,
        "added": added,
        "modified": modified,
        "removed": removed,
        "remote_file_count": len(remote_keys),
        "local_file_count": len(local_keys),
    }


def is_hardware_mismatch(local_product: str, remote_product: str) -> bool:
    l = (local_product or "").strip().lower()
    r = (remote_product or "").strip().lower()
    if not l or not r or l == "unknown" or r == "unknown":
        return False
    return l != r


def compute_device_diff(
    *,
    local_device: dict[str, Any],
    local_plugins: list[dict[str, Any]],
    remote_snapshot: dict[str, Any],
    destination_hashes: dict[str, dict[str, str] | None] | None = None,
) -> dict[str, Any]:
    """Compare remote device snapshot against local plugins and classify every item.

    destination_hashes holds the current files of the settings folder each plugin's import
    would write, by plugin folder. None means the folder exists but could not be read.
    """
    remote_device = remote_snapshot.get("device") or {}
    remote_plugins = remote_snapshot.get("plugins") or []

    local_hw = str(local_device.get("hardware_product") or "")
    remote_hw = str(remote_device.get("hardware_product") or "")
    hw_mismatch = is_hardware_mismatch(local_hw, remote_hw)

    local_by_folder = {p["folder_name"]: p for p in local_plugins}
    remote_by_folder = {p["folder_name"]: p for p in remote_plugins}

    items: list[dict[str, Any]] = []
    counts = {
        "missing_locally": 0,
        "version_mismatch": 0,
        "settings_differ": 0,
        "identical": 0,
        "local_only": 0,
    }

    for folder_name in sorted(remote_by_folder.keys(), key=str.lower):
        remote = remote_by_folder[folder_name]
        local = local_by_folder.get(folder_name)
        # Recheck old vault entries against today's rules, even for a missing local plugin.
        sensitive = bool(
            remote.get("hardware_sensitive") or (local and local.get("hardware_sensitive"))
            or hardware_sensitive(folder_name, remote.get("package_name", ""), remote.get("display_name", ""))
        )
        block_default = sensitive and hw_mismatch

        local_hashes: dict[str, str] | None = local.get("settings_hashes", {}) if local else {}
        if destination_hashes and folder_name in destination_hashes:
            local_hashes = destination_hashes[folder_name]
        unreadable = local_hashes is None
        settings_diff = _compute_settings_file_diff(
            local_hashes or {},
            remote.get("settings_hashes", {}),
        )
        if not remote.get("settings_complete"):
            settings_diff["removed"] = []
            settings_diff["differs"] = bool(settings_diff["added"] or settings_diff["modified"])
        remote_has_settings = bool(remote.get("has_settings")) or bool(remote.get("settings_hashes"))

        available = choices(remote["portable"]) if remote.get("portable") else {}
        current = choices(local["portable"]) if local and local.get("portable") else {}
        counts_by_kind = {k: len({v for _, v in rows}) if k == "collections" else len(rows)
                          for k, rows in available.items() if rows}
        additional = [k for k, rows in available.items() if rows - current.get(k, set())]

        if local is None:
            status = "missing_locally"
            default_install = not block_default
            default_import_settings = remote_has_settings and (not block_default)
        elif str(local.get("version", "")) != str(remote.get("version", "")):
            status = "version_mismatch"
            default_install = not block_default
            default_import_settings = (
                remote_has_settings and settings_diff["differs"] and (not block_default)
            )
        elif settings_diff["differs"] and remote_has_settings:
            status = "settings_differ"
            default_install = False
            default_import_settings = not block_default
        else:
            status = "identical"
            default_install = False
            default_import_settings = False

        if unreadable:
            default_import_settings = False  # The effect is unknown, so leave the choice to the user.
        if additional and status == "identical":
            status = "settings_differ"
        counts[status] += 1
        can_install = bool(remote.get("plugin_zip_blob_sha")) or (
            remote.get("source_type") == "store"
            and valid_store_artifact(remote.get("download_url") or "", remote.get("sha256") or "")
        )

        items.append(
            {
                "folder_name": folder_name,
                "display_name": remote.get("display_name") or folder_name,
                "author": remote.get("author") or "Unknown",
                "status": status,
                "source_type": remote.get("source_type") or "sideloaded",
                "requires_root": bool(remote.get("requires_root", False)),
                "hardware_sensitive": sensitive,
                "hardware_warning": block_default,
                "can_install": can_install,
                "local_version": local.get("version") if local else None,
                "remote_version": remote.get("version"),
                "heroic": bool(remote.get("heroic")),
                "portable_counts": counts_by_kind,
                "portable_defaults": [] if block_default else [k for k in additional if k != "hidden"],
                "has_remote_settings": remote_has_settings,
                "has_local_settings": unreadable or bool(local_hashes),
                "settings_complete": bool(remote.get("settings_complete")),
                "settings_unreadable": unreadable,
                "settings_folder": remote.get("settings_folder") or folder_name,
                "settings_diff": settings_diff,
                "default_install_plugin": default_install and can_install,
                "default_import_settings": default_import_settings,
                "default_uninstall_local": False,
            }
        )

    for folder_name in sorted(set(local_by_folder.keys()) - set(remote_by_folder.keys()), key=str.lower):
        local = local_by_folder[folder_name]
        counts["local_only"] += 1
        items.append(
            {
                "folder_name": folder_name,
                "display_name": local.get("display_name") or folder_name,
                "author": local.get("author") or "Unknown",
                "status": "local_only",
                "source_type": local.get("source_type") or "sideloaded",
                "requires_root": bool(local.get("requires_root", False)),
                "hardware_sensitive": bool(local.get("hardware_sensitive", False)),
                "hardware_warning": False,
                "can_install": False,
                "local_version": local.get("version"),
                "remote_version": None,
                "has_remote_settings": False,
                "has_local_settings": bool(local.get("has_settings", False)),
                "settings_folder": local.get("settings_folder") or folder_name,
                "settings_diff": {
                    "differs": False,
                    "added": [],
                    "modified": [],
                    "removed": [],
                    "remote_file_count": 0,
                    "local_file_count": len(local.get("settings_hashes", {})),
                },
                "default_install_plugin": False,
                "default_import_settings": False,
                "default_uninstall_local": False,
            }
        )

    return {
        "local_device": local_device,
        "remote_device": remote_device,
        "hardware_mismatch": hw_mismatch,
        "counts": counts,
        "items": items,
    }
