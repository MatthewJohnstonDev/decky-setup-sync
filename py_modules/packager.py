from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from .config import DEFAULT_REPO_BRANCH, MAX_BLOB_BYTES, VAULT_SCHEMA_VERSION, DeckyPaths

SKIP_ZIP_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", "node_modules"}
SKIP_ZIP_FILE_NAMES = {".DS_Store", "Thumbs.db"}
SKIP_ZIP_SUFFIXES = (".pyc", ".pyo")
FIXED_ZIP_DATE = (2024, 1, 1, 0, 0, 0)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_settings_hashes(settings_dir: Path | None) -> dict[str, str]:
    """Return sorted relative POSIX file paths mapped to SHA-256 hex digests."""
    if not settings_dir or not settings_dir.is_dir():
        return {}
    hashes: dict[str, str] = {}
    files = sorted(p for p in settings_dir.rglob("*") if p.is_file())
    for file_path in files:
        rel = file_path.relative_to(settings_dir).as_posix()
        if any(part in SKIP_ZIP_DIR_NAMES for part in file_path.relative_to(settings_dir).parts):
            continue
        if file_path.name in SKIP_ZIP_FILE_NAMES:
            continue
        hashes[rel] = sha256_bytes(file_path.read_bytes())
    return hashes


def build_sideloaded_zip(plugin_dir: Path, folder_name: str) -> bytes:
    """Repack a sideloaded plugin directory into a deterministic zip archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        all_files = sorted(p for p in plugin_dir.rglob("*") if p.is_file())
        for file_path in all_files:
            rel_parts = file_path.relative_to(plugin_dir).parts
            if any(part in SKIP_ZIP_DIR_NAMES for part in rel_parts):
                continue
            if file_path.name in SKIP_ZIP_FILE_NAMES or file_path.name.endswith(SKIP_ZIP_SUFFIXES):
                continue
            arcname = f"{folder_name}/{file_path.relative_to(plugin_dir).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            # Preserve executable bit for scripts/binaries cleanly on POSIX
            mode = file_path.stat().st_mode & 0o777
            if not mode:
                mode = 0o644
            info.external_attr = mode << 16
            zf.writestr(info, file_path.read_bytes())
    return buf.getvalue()


def _serialize_plugin_files(
    plugin: dict[str, Any],
    paths: DeckyPaths,
    *,
    plugin_prefix: str,
    max_blob_bytes: int,
    files: dict[str, bytes],
    warnings: list[dict[str, Any]],
) -> None:
    """Serialize a single plugin's meta.json, optional plugin.zip, and settings/ under plugin_prefix."""
    folder_name = plugin["folder_name"]

    if plugin["source_type"] == "sideloaded":
        plugin_dir = paths.plugins_dir / folder_name
        if plugin_dir.is_dir():
            zip_bytes = build_sideloaded_zip(plugin_dir, folder_name)
            if len(zip_bytes) > max_blob_bytes:
                warnings.append(
                    {
                        "plugin": folder_name,
                        "type": "blob_size_limit",
                        "path": f"{plugin_prefix}/plugin.zip",
                        "size_bytes": len(zip_bytes),
                        "limit_bytes": max_blob_bytes,
                        "message": (
                            f"Skipped plugin.zip for {folder_name} ({len(zip_bytes)} bytes exceeds "
                            f"limit of {max_blob_bytes} bytes)."
                        ),
                    }
                )
            else:
                files[f"{plugin_prefix}/plugin.zip"] = zip_bytes

    settings_folder = plugin.get("settings_folder") or folder_name
    settings_dir = paths.all_settings_dir / settings_folder
    written_settings_hashes: dict[str, str] = {}

    if settings_dir.is_dir():
        for rel_path in sorted(plugin.get("settings_hashes", {}).keys()):
            src_file = settings_dir / rel_path
            if not src_file.is_file():
                continue
            raw = src_file.read_bytes()
            repo_path = f"{plugin_prefix}/settings/{rel_path}"
            if len(raw) > max_blob_bytes:
                warnings.append(
                    {
                        "plugin": folder_name,
                        "type": "blob_size_limit",
                        "path": repo_path,
                        "size_bytes": len(raw),
                        "limit_bytes": max_blob_bytes,
                        "message": (
                            f"Skipped oversized settings file {rel_path} for {folder_name} "
                            f"({len(raw)} bytes exceeds limit of {max_blob_bytes} bytes)."
                        ),
                    }
                )
                continue
            files[repo_path] = raw
            written_settings_hashes[rel_path] = sha256_bytes(raw)

    meta_payload = {
        "folder_name": plugin["folder_name"],
        "package_name": plugin["package_name"],
        "display_name": plugin["display_name"],
        "version": plugin["version"],
        "author": plugin["author"],
        "source_type": plugin["source_type"],
        "store_channel": plugin["store_channel"],
        "upstream_repo": plugin["upstream_repo"],
        "download_url": plugin["download_url"],
        "sha256": plugin["sha256"],
        "requires_root": bool(plugin["requires_root"]),
        "hardware_sensitive": bool(plugin["hardware_sensitive"]),
        "settings_folder": settings_folder,
        "has_settings": bool(written_settings_hashes),
        "settings_hashes": written_settings_hashes,
        "settings_complete": written_settings_hashes.keys() == plugin.get("settings_hashes", {}).keys(),
    }
    files[f"{plugin_prefix}/meta.json"] = (
        json.dumps(meta_payload, indent=2, sort_keys=False) + "\n"
    ).encode("utf-8")


def build_vault_json() -> bytes:
    return (
        json.dumps(
            {
                "schema_version": VAULT_SCHEMA_VERSION,
                "default_branch": DEFAULT_REPO_BRANCH,
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")


def build_device_snapshot_files(
    device_manifest: dict[str, Any],
    scanned_plugins: list[dict[str, Any]],
    paths: DeckyPaths,
    *,
    excluded_folders: set[str] | list[str] | None = None,
    max_blob_bytes: int = MAX_BLOB_BYTES,
) -> dict[str, Any]:
    """Serialize device.json, plugin meta.json, settings files, and sideloaded plugin.zips."""
    excluded = set(excluded_folders or ())
    device_id = str(device_manifest["device_id"])
    prefix = f"devices/{device_id}"

    files: dict[str, bytes] = {}
    warnings: list[dict[str, Any]] = []
    included_plugins = [p for p in scanned_plugins if p["folder_name"] not in excluded]

    manifest_copy = dict(device_manifest)
    manifest_copy["plugin_count"] = len(included_plugins)
    files[f"{prefix}/device.json"] = (
        json.dumps(manifest_copy, indent=2, sort_keys=False) + "\n"
    ).encode("utf-8")

    for plugin in included_plugins:
        _serialize_plugin_files(
            plugin,
            paths,
            plugin_prefix=f"{prefix}/plugins/{plugin['folder_name']}",
            max_blob_bytes=max_blob_bytes,
            files=files,
            warnings=warnings,
        )

    return {
        "vault_file": build_vault_json(),
        "files": files,
        "warnings": warnings,
        "included_count": len(included_plugins),
        "excluded_count": len(scanned_plugins) - len(included_plugins),
    }


def build_master_plugin_files(
    scanned_plugins: list[dict[str, Any]],
    paths: DeckyPaths,
    *,
    included_folders: set[str] | list[str],
    max_blob_bytes: int = MAX_BLOB_BYTES,
) -> dict[str, Any]:
    """Serialize selected plugins for master/plugins/<folder>/."""
    included = set(included_folders)
    files: dict[str, bytes] = {}
    warnings: list[dict[str, Any]] = []
    published_folders: list[str] = []

    for plugin in scanned_plugins:
        folder = plugin["folder_name"]
        if folder not in included:
            continue
        published_folders.append(folder)
        _serialize_plugin_files(
            plugin,
            paths,
            plugin_prefix=f"master/plugins/{folder}",
            max_blob_bytes=max_blob_bytes,
            files=files,
            warnings=warnings,
        )

    return {
        "vault_file": build_vault_json(),
        "files": files,
        "warnings": warnings,
        "published_folders": published_folders,
    }
