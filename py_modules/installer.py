from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import (
    SELF_PLUGIN_NAMES,
    DeckyPaths,
    atomic_write_json,
    build_ssl_context,
    read_json_file,
    valid_store_artifact,
)
from .github_client import GitHubClient

DownloadFn = Callable[[str, float], bytes]
ProgressCb = Callable[[dict[str, Any]], None]


class InstallError(Exception):
    """Raised when staging, verification, or applying a pull fails."""


def sanitize_folder_name(name: str) -> str:
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise InstallError(f"Unsafe plugin or settings folder name: {name!r}")
    if re.search(r"[\x00]", name):
        raise InstallError(f"Invalid folder name: {name!r}")
    return name


def _default_download(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "DeckySync/1.0 (+https://github.com/MatthewJohnstonDev/decky-sync)",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
        return resp.read()


def safe_extract_zip(zip_bytes: bytes, dest_plugin_dir: Path, expected_folder_name: str) -> None:
    """Safely extract a plugin zip into dest_plugin_dir, flattening a single top-level wrapper dir.

    Prevents Zip Slip path traversal outside dest_plugin_dir.
    """
    sanitize_folder_name(expected_folder_name)
    if dest_plugin_dir.exists():
        shutil.rmtree(dest_plugin_dir)
    dest_plugin_dir.mkdir(parents=True, exist_ok=True)
    resolved_dest = dest_plugin_dir.resolve()

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        non_empty_roots = set()
        for info in infos:
            parts = [p for p in Path(info.filename).parts if p not in ("", ".")]
            if not parts:
                continue
            if any(p == ".." for p in parts):
                raise InstallError(f"Blocked Zip Slip path entry: {info.filename}")
            non_empty_roots.add(parts[0])

        strip_prefix = ""
        # Store zips wrap contents in `<PluginFolder>/...`; flatten if all files share one top folder
        if len(non_empty_roots) == 1:
            only_root = next(iter(non_empty_roots))
            has_nested = any(
                len([p for p in Path(i.filename).parts if p not in ("", ".")]) > 1 for i in infos
            )
            if has_nested:
                strip_prefix = only_root

        for info in infos:
            parts = [p for p in Path(info.filename).parts if p not in ("", ".")]
            if not parts:
                continue
            if strip_prefix and parts[0] == strip_prefix:
                parts = parts[1:]
            if not parts:
                continue
            target = (dest_plugin_dir / Path(*parts)).resolve()
            try:
                target.relative_to(resolved_dest)
            except ValueError as exc:
                raise InstallError(f"Blocked Zip Slip extraction outside target dir: {info.filename}") from exc

            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)

            perm = (info.external_attr >> 16) & 0o777
            if perm and os.name == "posix":
                try:
                    os.chmod(target, perm)
                except OSError:
                    pass


def _resolve_decky_user_ids(paths: DeckyPaths) -> tuple[int, int] | None:
    if os.name != "posix":
        return None
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    try:
        st = os.stat(paths.user_home)
        return st.st_uid, st.st_gid
    except OSError:
        return 1000, 1000


def apply_posix_ownership(target_dir: Path, *, requires_root: bool, paths: DeckyPaths) -> None:
    """Apply root:root (for 'root' plugins) or Decky user UID:GID recursively when running as root."""
    user_ids = _resolve_decky_user_ids(paths)
    if user_ids is None or not target_dir.exists():
        return
    uid, gid = (0, 0) if requires_root else user_ids
    try:
        os.chown(target_dir, uid, gid)
        for root, dirs, files in os.walk(target_dir):
            root_path = Path(root)
            os.chown(root_path, uid, gid)
            for d in dirs:
                os.chown(root_path / d, uid, gid)
            for f in files:
                os.chown(root_path / f, uid, gid)
    except OSError:
        pass


def create_rollback_snapshot(
    paths: DeckyPaths,
    *,
    affected_plugins: list[str],
    affected_settings: list[str],
    remote_device_id: str,
) -> Path:
    """Save pre-pull plugins & settings folders into $DECKY_PLUGIN_RUNTIME_DIR/local-rollback.tar.gz."""
    paths.runtime_dir.mkdir(parents=True, exist_ok=True)
    archive_path = paths.rollback_archive_path

    existed_plugins: list[str] = []
    existed_settings: list[str] = []

    def validate_member(member: tarfile.TarInfo) -> tarfile.TarInfo:
        if not (member.isfile() or member.isdir()):
            raise InstallError(f"Cannot back up unsupported file type: {member.name}")
        return member

    def write_archive(tar: tarfile.TarFile) -> None:
        for folder in sorted(set(affected_plugins)):
            sanitize_folder_name(folder)
            if folder.lower() in SELF_PLUGIN_NAMES:
                continue
            p_dir = paths.plugins_dir / folder
            if p_dir.exists() or p_dir.is_symlink():
                if p_dir.is_symlink() or not p_dir.is_dir():
                    raise InstallError(f"Expected a plugin directory: {folder}")
                existed_plugins.append(folder)
                tar.add(p_dir, arcname=f"plugins/{folder}", filter=validate_member)

        for s_folder in sorted(set(affected_settings)):
            sanitize_folder_name(s_folder)
            if s_folder.lower() in SELF_PLUGIN_NAMES:
                continue
            s_dir = paths.all_settings_dir / s_folder
            if s_dir.exists() or s_dir.is_symlink():
                if s_dir.is_symlink() or not s_dir.is_dir():
                    raise InstallError(f"Expected a settings directory: {s_folder}")
                existed_settings.append(s_folder)
                tar.add(s_dir, arcname=f"settings/{s_folder}", filter=validate_member)

        manifest = {
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "remote_device_id": remote_device_id,
            "affected_plugins": sorted(set(affected_plugins)),
            "affected_settings": sorted(set(affected_settings)),
            "existed_plugins": existed_plugins,
            "existed_settings": existed_settings,
        }
        manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
        info = tarfile.TarInfo(name="_rollback_manifest.json")
        info.size = len(manifest_bytes)
        tar.addfile(info, io.BytesIO(manifest_bytes))

    # Settings can contain credentials. Keep the temporary and final archive private.
    stream = tempfile.NamedTemporaryFile(dir=paths.runtime_dir, delete=False)
    try:
        with stream, tarfile.open(fileobj=stream, mode="w:gz") as tar:
            write_archive(tar)
        os.replace(stream.name, archive_path)
    finally:
        Path(stream.name).unlink(missing_ok=True)
    return archive_path


def _validate_rollback_members(members: list[tarfile.TarInfo], dest_root: Path) -> None:
    resolved_root = dest_root.resolve()
    for member in members:
        if not (member.isfile() or member.isdir()):
            raise InstallError(f"Blocked unsupported rollback archive member: {member.name}")
        if ".." in Path(member.name).parts:
            raise InstallError(f"Blocked path traversal in rollback archive: {member.name}")
        target = (dest_root / member.name).resolve()
        try:
            target.relative_to(resolved_root)
        except ValueError as exc:
            raise InstallError(f"Rollback archive target outside root: {member.name}") from exc


def trigger_detached_decky_restart(delay_seconds: float = 1.2) -> bool:
    """Spawn detached plugin_loader.service restart after RPC response finishes."""
    if os.name != "posix":
        return False
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return False
    delay = max(0.2, float(delay_seconds))
    try:
        subprocess.Popen(
            ["sh", "-c", f"sleep {delay:.1f} && systemctl restart plugin_loader.service"],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False
    return True


def restore_rollback_snapshot(
    paths: DeckyPaths,
    *,
    trigger_restart: bool = False,
    write_receipt: bool = True,
) -> dict[str, Any]:
    """Restore plugins and settings from $DECKY_PLUGIN_RUNTIME_DIR/local-rollback.tar.gz."""
    archive_path = paths.rollback_archive_path
    if not archive_path.is_file():
        raise InstallError("No offline rollback snapshot found.")

    with tarfile.open(archive_path, "r:gz") as tar:
        manifest_member = tar.getmember("_rollback_manifest.json")
        raw_manifest = tar.extractfile(manifest_member)
        if raw_manifest is None:
            raise InstallError("Rollback manifest is missing or unreadable.")
        manifest = json.loads(raw_manifest.read().decode("utf-8"))

        extract_members = [
            m for m in tar.getmembers() if m.name.startswith(("plugins/", "settings/"))
        ]
        _validate_rollback_members(extract_members, paths.decky_home)

        for folder in manifest.get("affected_plugins", []):
            sanitize_folder_name(folder)
            if folder.lower() in SELF_PLUGIN_NAMES:
                continue
            target = paths.plugins_dir / folder
            if target.exists():
                shutil.rmtree(target)

        for s_folder in manifest.get("affected_settings", []):
            sanitize_folder_name(s_folder)
            if s_folder.lower() in SELF_PLUGIN_NAMES:
                continue
            target = paths.all_settings_dir / s_folder
            if target.exists():
                shutil.rmtree(target)

        paths.plugins_dir.mkdir(parents=True, exist_ok=True)
        paths.all_settings_dir.mkdir(parents=True, exist_ok=True)
        tar.extractall(paths.decky_home, members=extract_members, filter="data")

    for folder in manifest.get("existed_plugins", []):
        plugin_dir = paths.plugins_dir / sanitize_folder_name(folder)
        plugin_meta = read_json_file(plugin_dir / "plugin.json", {})
        flags = plugin_meta.get("flags") if isinstance(plugin_meta, dict) else []
        requires_root = isinstance(flags, list) and any(str(flag).lower() == "root" for flag in flags)
        apply_posix_ownership(plugin_dir, requires_root=requires_root, paths=paths)

    for folder in manifest.get("existed_settings", []):
        settings_dir = paths.all_settings_dir / sanitize_folder_name(folder)
        apply_posix_ownership(settings_dir, requires_root=False, paths=paths)

    receipt = {
        "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "action": "rollback",
        "source_device_id": manifest.get("remote_device_id", ""),
        "restored_plugins": len(manifest.get("existed_plugins", [])),
        "restored_settings": len(manifest.get("existed_settings", [])),
        "acknowledged": False,
    }
    if write_receipt:
        atomic_write_json(paths.receipt_path, receipt)

    restarted = False
    if trigger_restart:
        restarted = trigger_detached_decky_restart()

    return {
        "restored": True,
        "receipt": receipt,
        "restart_scheduled": restarted,
    }


def apply_pull_plan(
    *,
    paths: DeckyPaths,
    remote_snapshot: dict[str, Any],
    selections: list[dict[str, Any]],
    github_client: GitHubClient | None = None,
    token: str = "",
    owner: str = "",
    repo: str = "",
    progress_cb: ProgressCb | None = None,
    download_fn: DownloadFn | None = None,
    trigger_restart: bool = True,
) -> dict[str, Any]:
    """Stage and verify downloads, back up local files, then apply and restart."""
    dl = download_fn or _default_download
    remote_device = remote_snapshot.get("device") or {}
    remote_device_id = str(remote_device.get("device_id") or "remote-device")
    remote_by_folder = {p["folder_name"]: p for p in (remote_snapshot.get("plugins") or [])}

    def emit(phase: str, current: int, total: int, message: str, item: str = "") -> None:
        if progress_cb:
            progress_cb(
                {
                    "status": "running",
                    "phase": phase,
                    "current": current,
                    "total": total,
                    "percent": int(round((current / total) * 100)) if total > 0 else 100,
                    "current_item": item,
                    "message": message,
                }
            )

    active_items = [
        sel
        for sel in selections
        if sel.get("install_plugin") or sel.get("import_settings") or sel.get("uninstall_local")
    ]
    # Each action is staged and applied separately, with one shared rollback backup.
    total_steps = 1 + 2 * sum(
        bool(sel.get(action))
        for sel in active_items
        for action in ("install_plugin", "import_settings", "uninstall_local")
    )
    step = 0

    # Prepare clean staging directory in $DECKY_PLUGIN_RUNTIME_DIR/staging/
    staging_root = paths.staging_dir
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(mode=0o700, parents=True)
    staged_plugins_dir = staging_root / "plugins"
    staged_settings_dir = staging_root / "settings"
    staged_plugins_dir.mkdir(parents=True, exist_ok=True)
    staged_settings_dir.mkdir(parents=True, exist_ok=True)

    affected_plugins: list[str] = []
    affected_settings: list[str] = []
    staged_plugin_meta: dict[str, dict[str, Any]] = {}
    staged_settings_meta: dict[str, dict[str, Any]] = {}
    uninstall_folders: list[str] = []

    rollback_ready = False
    receipt_written = False
    previous_receipt = read_json_file(paths.receipt_path, None)
    try:
        # Phase 1: Stage & verify everything BEFORE touching $DECKY_HOME
        for sel in active_items:
            folder_name = sanitize_folder_name(str(sel["folder_name"]))
            if folder_name.lower() in SELF_PLUGIN_NAMES:
                continue

            if sel.get("uninstall_local"):
                affected_plugins.append(folder_name)
                uninstall_folders.append(folder_name)
                step += 1
                emit("staging", step, total_steps, f"Marked {folder_name} for removal", folder_name)
                continue

            remote = remote_by_folder.get(folder_name)
            if not remote:
                raise InstallError(f"Plugin {folder_name} missing from remote snapshot.")

            if sel.get("install_plugin"):
                emit("staging", step, total_steps, f"Downloading & verifying {folder_name}", folder_name)
                zip_bytes: bytes | None = None
                source_type = str(remote.get("source_type") or "sideloaded")
                download_url = str(remote.get("download_url") or "")
                expected_sha = str(remote.get("sha256") or "").strip().lower()
                blob_sha = str(remote.get("plugin_zip_blob_sha") or "")

                if source_type == "store" and valid_store_artifact(download_url, expected_sha):
                    zip_bytes = dl(download_url, 30.0)
                    actual_sha = hashlib.sha256(zip_bytes).hexdigest()
                    if actual_sha != expected_sha:
                        raise InstallError(
                            f"SHA-256 mismatch for {folder_name}: expected {expected_sha}, got {actual_sha}"
                        )
                elif blob_sha and github_client is not None:
                    zip_bytes = github_client.get_blob_bytes(token, owner, repo, blob_sha)
                elif source_type == "store":
                    raise InstallError(f"Store install for {folder_name} needs an HTTPS URL and SHA-256 checksum.")
                else:
                    raise InstallError(
                        f"No download URL or repository plugin.zip available for {folder_name}."
                    )

                plugin_dir = staged_plugins_dir / folder_name
                safe_extract_zip(zip_bytes, plugin_dir, folder_name)
                manifest = read_json_file(plugin_dir / "plugin.json", None)
                if not isinstance(manifest, dict) or not manifest.get("name"):
                    raise InstallError(f"Missing or invalid plugin.json for {folder_name}.")
                flags = manifest.get("flags", [])
                if not isinstance(flags, list):
                    raise InstallError(f"Invalid plugin flags for {folder_name}.")
                if any(str(flag).strip().lower() == "root" for flag in flags) and not remote.get("requires_root"):
                    raise InstallError(f"{folder_name} requests root access missing from the preview.")
                affected_plugins.append(folder_name)
                staged_plugin_meta[folder_name] = remote
                step += 1
                emit("staging", step, total_steps, f"Staged {folder_name}", folder_name)

            if sel.get("import_settings"):
                settings_folder = sanitize_folder_name(
                    str(remote.get("settings_folder") or folder_name)
                )
                if settings_folder.lower() in SELF_PLUGIN_NAMES:
                    raise InstallError(f"Cannot import Decky Sync settings: {settings_folder}")
                settings_blobs = remote.get("settings_blobs") or {}
                if not settings_blobs or github_client is None:
                    raise InstallError(f"No settings available for {folder_name}.")
                dest_settings = staged_settings_dir / settings_folder
                local_settings = paths.all_settings_dir / settings_folder
                if not remote.get("settings_complete") and local_settings.is_dir() and not local_settings.is_symlink():
                    shutil.copytree(local_settings, dest_settings, symlinks=True, dirs_exist_ok=True)
                dest_settings.mkdir(parents=True, exist_ok=True)
                for rel_path, sha in settings_blobs.items():
                    parts = [p for p in Path(rel_path).parts if p not in ("", ".")]
                    if not parts or any(p == ".." for p in parts):
                        raise InstallError(f"Blocked unsafe settings path: {rel_path}")
                    target_file = (dest_settings / Path(*parts)).resolve()
                    target_file.relative_to(dest_settings.resolve())
                    raw_bytes = github_client.get_blob_bytes(token, owner, repo, sha)
                    if hashlib.sha256(raw_bytes).hexdigest() != remote["settings_hashes"][rel_path]:
                        raise InstallError(f"Settings checksum mismatch for {folder_name}/{rel_path}.")
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    target_file.write_bytes(raw_bytes)
                affected_settings.append(settings_folder)
                staged_settings_meta[settings_folder] = remote
                step += 1
                emit("staging", step, total_steps, f"Staged settings for {folder_name}", folder_name)

        # Phase 2: Create offline local rollback backup before mutating $DECKY_HOME
        if not affected_plugins and not affected_settings:
            raise InstallError("No changes selected. The previous rollback snapshot was kept.")
        emit("backup", step, total_steps, "Creating offline rollback snapshot")
        create_rollback_snapshot(
            paths,
            affected_plugins=affected_plugins,
            affected_settings=affected_settings,
            remote_device_id=remote_device_id,
        )
        rollback_ready = True
        step += 1

        # Phase 3: Apply staged changes with rollback available
        paths.plugins_dir.mkdir(parents=True, exist_ok=True)
        paths.all_settings_dir.mkdir(parents=True, exist_ok=True)

        installed_plugins: list[str] = []
        imported_settings: list[str] = []
        uninstalled_plugins: list[str] = []

        for folder_name in uninstall_folders:
            target = paths.plugins_dir / folder_name
            if target.exists():
                shutil.rmtree(target)
                uninstalled_plugins.append(folder_name)
            step = min(total_steps, step + 1)
            emit("applying", step, total_steps, f"Removed {folder_name}", folder_name)

        for folder_name, meta in staged_plugin_meta.items():
            src_dir = staged_plugins_dir / folder_name
            dest_dir = paths.plugins_dir / folder_name
            if dest_dir.exists():
                shutil.rmtree(dest_dir)
            shutil.move(str(src_dir), str(dest_dir))
            apply_posix_ownership(
                dest_dir,
                requires_root=bool(meta.get("requires_root", False)),
                paths=paths,
            )
            installed_plugins.append(folder_name)
            step = min(total_steps, step + 1)
            emit("applying", step, total_steps, f"Installed {folder_name}", folder_name)

        for settings_folder in staged_settings_meta:
            src_s = staged_settings_dir / settings_folder
            dest_s = paths.all_settings_dir / settings_folder
            if dest_s.exists():
                shutil.rmtree(dest_s)
            shutil.move(str(src_s), str(dest_s))
            apply_posix_ownership(dest_s, requires_root=False, paths=paths)
            imported_settings.append(settings_folder)
            step = min(total_steps, step + 1)
            emit("applying", step, total_steps, f"Applied settings for {settings_folder}", settings_folder)

        receipt = {
            "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "action": "pull",
            "source_device_id": remote_device_id,
            "source_display_name": remote_device.get("display_name") or remote_device_id,
            "installed_plugins": installed_plugins,
            "imported_settings": imported_settings,
            "uninstalled_plugins": uninstalled_plugins,
            "acknowledged": False,
        }
        atomic_write_json(paths.receipt_path, receipt)
        receipt_written = True
    except Exception as exc:
        if not rollback_ready:
            raise
        try:
            restore_rollback_snapshot(paths, write_receipt=False)
            if receipt_written:
                if previous_receipt is None:
                    paths.receipt_path.unlink(missing_ok=True)
                else:
                    atomic_write_json(paths.receipt_path, previous_receipt)
        except Exception as recovery_error:
            raise InstallError(
                f"Pull failed: {exc}. Automatic rollback failed: {recovery_error}. "
                "The offline rollback archive is still available."
            ) from exc
        raise InstallError(f"Pull failed: {exc}. Restored the pre-pull files.") from exc
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)

    restart_scheduled = trigger_restart and trigger_detached_decky_restart(1.2)
    return {
        "success": True,
        "receipt": receipt,
        "restart_scheduled": restart_scheduled,
    }
