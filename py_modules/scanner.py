from __future__ import annotations

import json
import os
import stat
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import (
    SELF_PLUGIN_NAMES,
    DeckyPaths,
    build_ssl_context,
    hardware_sensitive,
    valid_store_artifact,
)
from .schedule import BackupDeferred
from .portable import heroic, protected_settings
from .packager import compute_settings_hashes

STORE_ENDPOINT = "https://plugins.deckbrew.xyz/plugins"


def fetch_store_catalog(
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> list[dict[str, Any]]:
    """Fetch official Decky Store plugin catalog, returning [] on offline/network failures."""
    req = urllib.request.Request(
        STORE_ENDPOINT,
        headers={
            "Accept": "application/json",
            "User-Agent": "DeckySync/1.0 (+https://github.com/MatthewJohnstonDev/decky-sync)",
        },
        method="GET",
    )
    try:
        if opener is not None:
            raw = opener(req, timeout)
        else:
            with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
                raw = resp.read()
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, list) else []
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return []


def _normalize_key(value: str) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def resolve_settings_directory(
    settings_root: Path,
    *,
    folder_name: str,
    package_name: str,
    display_name: str,
) -> Path | None:
    """Resolve matching $DECKY_HOME/settings/<dir> checking folder name, package name, and display name."""
    if not settings_root.is_dir():
        return None
    # Metadata is a possible directory name, never a path or an alias for our credentials.
    candidates = [
        name for name in (folder_name, package_name, display_name)
        if name and name not in (".", "..") and not any(c in name for c in "/\\\0")
        and not Path(name).drive and name.lower() not in SELF_PLUGIN_NAMES
    ]
    for candidate in candidates:
        direct = settings_root / candidate
        if not direct.is_symlink() and direct.is_dir():
            return direct

    normalized_targets = {_normalize_key(c) for c in candidates} - {""}
    for entry in sorted(settings_root.iterdir()):
        if entry.name.lower() in SELF_PLUGIN_NAMES or entry.is_symlink():
            continue
        if _normalize_key(entry.name) in normalized_targets and entry.is_dir():
            return entry
    return None


def _build_store_lookup(store_catalog: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for entry in store_catalog:
        if not isinstance(entry, dict):
            continue
        for key_field in ("name", "id"):
            val = str(entry.get(key_field, "")).strip()
            if val:
                lookup[_normalize_key(val)] = entry
        source = str(entry.get("source", "")).strip().rstrip("/")
        if "/" in source:
            repo_tail = source.split("/")[-1]
            if repo_tail:
                lookup.setdefault(_normalize_key(repo_tail), entry)
    return lookup


def _match_store_version(
    store_entry: dict[str, Any],
    installed_version: str,
) -> dict[str, Any] | None:
    versions = store_entry.get("versions")
    if not isinstance(versions, list):
        return None
    normalized_installed = installed_version.lstrip("v").strip()
    for ver in versions:
        if not isinstance(ver, dict):
            continue
        ver_name = str(ver.get("name", "")).lstrip("v").strip()
        if ver_name == normalized_installed:
            return ver
    return None


def _read_metadata(directory: int, name: str, strict: bool) -> dict[str, Any]:
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                data = json.load(stream)
                if isinstance(data, dict) and (data or name == "package.json"):
                    return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        pass
    if strict:
        raise BackupDeferred("A plugin manifest could not be read. Check installed plugins.")
    return {}


def scan_local_plugins(
    paths: DeckyPaths,
    *,
    store_catalog: list[dict[str, Any]] | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Scan installed Decky plugins & settings directories (excluding decky-sync itself)."""
    if not paths.plugins_dir.is_dir():
        return []

    catalog = store_catalog if store_catalog is not None else fetch_store_catalog()
    store_lookup = _build_store_lookup(catalog)
    results: list[dict[str, Any]] = []

    for entry in sorted(paths.plugins_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_symlink() or not entry.is_dir() or entry.resolve() == paths.plugin_dir.resolve():
            continue
        folder_name = entry.name
        if folder_name.lower() in SELF_PLUGIN_NAMES or folder_name.startswith("."):
            continue

        if any((entry / name).is_symlink() for name in ("plugin.json", "package.json")):
            if strict:
                raise BackupDeferred("A plugin manifest is a symbolic link.")
            continue
        directory = os.open(entry, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            plugin_json = _read_metadata(directory, "plugin.json", strict)
            package_json = _read_metadata(directory, "package.json", strict) if plugin_json else {}
        finally:
            os.close(directory)
        if not isinstance(plugin_json, dict) or not plugin_json:
            # Ignore non-plugin utility folders
            continue

        display_name = str(plugin_json.get("name") or folder_name).strip()
        package_name = str(package_json.get("name") or folder_name.lower()).strip()
        version = str(package_json.get("version") or plugin_json.get("version") or "0.0.0").strip()
        author = str(plugin_json.get("author") or package_json.get("author") or "Unknown").strip()
        flags = plugin_json.get("flags") if isinstance(plugin_json.get("flags"), list) else []
        requires_root = "root" in [str(f).strip().lower() for f in flags]
        publish = plugin_json.get("publish") if isinstance(plugin_json.get("publish"), dict) else {}
        tags = publish.get("tags") if isinstance(publish.get("tags"), list) else []

        settings_dir = resolve_settings_directory(
            paths.all_settings_dir,
            folder_name=folder_name,
            package_name=package_name,
            display_name=display_name,
        )
        if settings_dir and settings_dir.resolve() == paths.settings_dir.resolve():
            settings_dir = None
        settings_folder = settings_dir.name if settings_dir else folder_name
        protected = protected_settings(settings_folder, folder_name, package_name, display_name)
        settings_hashes = {} if protected else compute_settings_hashes(settings_dir)

        # Match against Decky Store API
        store_entry = None
        for candidate in (display_name, folder_name, package_name):
            norm = _normalize_key(candidate)
            if norm in store_lookup:
                store_entry = store_lookup[norm]
                break

        source_type = "sideloaded"
        upstream_repo = ""
        download_url = ""
        sha256_hash = ""

        if store_entry is not None:
            upstream_repo = str(store_entry.get("source", "")).strip()
            matched_ver = _match_store_version(store_entry, version)
            if matched_ver is not None:
                ver_hash = str(matched_ver.get("hash") or "").strip()
                artifact = str(matched_ver.get("artifact") or "").strip()
                if not artifact and ver_hash:
                    artifact = f"https://cdn.tzatzikiweeb.moe/file/steam-deck-homebrew/versions/{ver_hash}.zip"
                if valid_store_artifact(artifact, ver_hash):
                    source_type = "store"
                    download_url = artifact
                    sha256_hash = ver_hash

        results.append(
            {
                "folder_name": folder_name,
                "package_name": package_name,
                "display_name": display_name,
                "version": version,
                "author": author,
                "source_type": source_type,
                "store_channel": "stable",
                "upstream_repo": upstream_repo,
                "download_url": download_url,
                "sha256": sha256_hash,
                "requires_root": requires_root,
                "hardware_sensitive": hardware_sensitive(folder_name, package_name, display_name, *map(str, tags)),
                "heroic": heroic(folder_name, package_name, display_name),
                "settings_folder": settings_folder,
                "has_settings": bool(settings_hashes),
                "settings_hashes": settings_hashes,
            }
        )

    return results


def build_device_manifest(
    config: dict[str, Any],
    *,
    hardware_product: str,
    steamos_version: str,
    decky_version: str,
    plugin_count: int,
    last_pushed_at: str | None = None,
) -> dict[str, Any]:
    timestamp = last_pushed_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "device_id": config["device_id"],
        "display_name": config["display_name"],
        "hardware_product": hardware_product,
        "steamos_version": steamos_version,
        "decky_version": decky_version,
        "last_pushed_at": timestamp,
        "plugin_count": plugin_count,
        "device_specific_plugins": list(config.get("device_specific_plugins") or []),
        "last_synced_master_rev": int(config.get("last_synced_master_rev") or 0),
    }
