from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

from . import portable
from .schedule import BackupDeferred
from .config import DEFAULT_REPO_BRANCH, MAX_BLOB_BYTES, SELF_PLUGIN_NAMES, VAULT_SCHEMA_VERSION, DeckyPaths

SKIP_ZIP_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", "node_modules"}
SKIP_ZIP_FILE_NAMES = {".DS_Store", "Thumbs.db"}
SKIP_ZIP_SUFFIXES = (".pyc", ".pyo")
FIXED_ZIP_DATE = (2024, 1, 1, 0, 0, 0)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _backup_files(root: Path, *, skipped_links: list[Path] | None = None) -> Iterator[tuple[str, BinaryIO]]:
    """Pin live directories and open each file relative to its parent without following links."""
    def visit(parent: int, prefix: str) -> Iterator[tuple[str, BinaryIO]]:
        for name in sorted(os.listdir(parent)):
            rel = prefix + name
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                if skipped_links is not None:
                    skipped_links.append(root / rel)
            elif stat.S_ISDIR(info.st_mode) and name not in SKIP_ZIP_DIR_NAMES:
                child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                try:
                    yield from visit(child, rel + "/")
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode) and name not in SKIP_ZIP_FILE_NAMES:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                with os.fdopen(fd, "rb") as stream:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        raise OSError("File changed during backup.")
                    yield rel, stream

    parent = os.open(root.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        directory = os.open(root.name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            yield from visit(directory, "")
        finally:
            os.close(directory)
    finally:
        os.close(parent)


def compute_settings_hashes(settings_dir: Path | None) -> dict[str, str]:
    """Return relative POSIX file paths mapped to SHA-256 hex digests."""
    if not settings_dir:
        return {}
    hashes: dict[str, str] = {}
    for rel, stream in _backup_files(settings_dir):
        hashes[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def build_sideloaded_zip(plugin_dir: Path, folder_name: str) -> bytes:
    """Repack a sideloaded plugin directory into a deterministic zip archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel, src in _backup_files(plugin_dir):
            if rel.endswith(SKIP_ZIP_SUFFIXES):
                continue
            arcname = f"{folder_name}/{rel}"
            info = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            # Preserve executable bit for scripts/binaries cleanly on POSIX
            mode = os.fstat(src.fileno()).st_mode & 0o777
            if not mode:
                mode = 0o644
            info.external_attr = mode << 16
            with zf.open(info, "w") as dst:
                shutil.copyfileobj(src, dst)
    return buf.getvalue()


def _serialize_plugin_files(
    plugin: dict[str, Any],
    paths: DeckyPaths,
    *,
    plugin_prefix: str,
    max_blob_bytes: int,
    files: dict[str, bytes],
    warnings: list[dict[str, Any]],
    automatic: bool,
) -> None:
    """Serialize a single plugin's meta.json, optional plugin.zip, and settings/ under plugin_prefix."""
    folder_name = plugin["folder_name"]

    if plugin["source_type"] == "sideloaded":
        plugin_dir = paths.plugins_dir / folder_name
        if not plugin_dir.is_symlink() and plugin_dir.is_dir():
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
    skipped_links: list[Path] = []

    if (
        plugin.get("settings_hashes")
        and not portable.protected_settings(settings_folder, folder_name, plugin["package_name"], plugin["display_name"])
        and settings_folder.lower() not in SELF_PLUGIN_NAMES
        and settings_dir.parent == paths.all_settings_dir
        and settings_dir.resolve() != paths.settings_dir.resolve()
    ):
        # Re-check the directory tree in case a link replaced a file since the scan.
        for rel_path, stream in _backup_files(settings_dir, skipped_links=skipped_links):
            if rel_path not in plugin["settings_hashes"]:
                if automatic:
                    raise BackupDeferred("Settings changed during backup.")
                continue
            size = os.fstat(stream.fileno()).st_size
            repo_path = f"{plugin_prefix}/settings/{rel_path}"
            if size <= max_blob_bytes:
                raw = stream.read(max_blob_bytes + 1)
                size = len(raw)
                if size <= max_blob_bytes:
                    files[repo_path] = raw
                    written_settings_hashes[rel_path] = sha256_bytes(raw)
                    continue
            warnings.append(
                {
                    "plugin": folder_name,
                    "type": "blob_size_limit",
                    "path": repo_path,
                    "size_bytes": size,
                    "limit_bytes": max_blob_bytes,
                    "message": (
                        f"Skipped oversized settings file {rel_path} for {folder_name} "
                        f"({size} bytes exceeds limit of {max_blob_bytes} bytes)."
                    ),
                }
            )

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
        "settings_complete": (
            not skipped_links and written_settings_hashes.keys() == plugin.get("settings_hashes", {}).keys()
        ),
    }
    if automatic and (
        not meta_payload["settings_complete"] or written_settings_hashes != plugin["settings_hashes"]
        or (plugin["source_type"] == "sideloaded" and f"{plugin_prefix}/plugin.zip" not in files)
    ):
        raise BackupDeferred("Incomplete backup. Check settings links, file sizes and plugin files.")
    if plugin.get("heroic") and plugin.get("portable") is not None:
        hashes = {}
        for kind in portable.KINDS:
            data = portable.encode(portable.select(kind, plugin["portable"].get(kind)))
            if len(data) > max_blob_bytes:
                raise ValueError("Heroic backup exceeds the vault file size limit.")
            files[f"{plugin_prefix}/portable/{kind}.json"] = data
            hashes[kind] = sha256_bytes(data)
        meta_payload["portable_hashes"] = hashes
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
    automatic: bool = False,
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
            automatic=automatic,
        )

    return {
        "vault_file": build_vault_json(),
        "files": files,
        "warnings": warnings,
        "included_count": len(included_plugins),
        "excluded_count": len(scanned_plugins) - len(included_plugins),
    }
