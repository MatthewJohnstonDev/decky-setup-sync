from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Callable

from . import portable
from .config import (
    IMPORT_STATE_DIR,
    ROLLBACK_ARCHIVE,
    SELF_PLUGIN_NAMES,
    USER_AGENT,
    DeckyPaths,
    atomic_write_json,
    build_ssl_context,
    read_json_file,
    trusted_archive,
    trusted_directory,
    valid_store_artifact,
)
from .github_client import GitHubClient
from .packager import compute_settings_hashes

try:
    import decky
except ImportError:  # Tests run outside Decky Loader.
    decky = None

DownloadFn = Callable[[str, float], bytes]
ProgressCb = Callable[[dict[str, Any]], None]


class InstallError(Exception):
    """Raised when staging, verification, or applying a pull fails.

    outcome says what happened to the local files: "unchanged", "restored" after a
    clean rollback, or "recovery" when putting them back failed too. reason is the
    original problem, without the outcome repeated in the message.
    """

    def __init__(self, message: str, *, outcome: str = "unchanged", reason: str = "") -> None:
        super().__init__(message)
        self.outcome = outcome
        self.reason = reason or message


class PreviewChangedError(InstallError):
    """The reviewed comparison no longer matches the vault or device."""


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
            "User-Agent": USER_AGENT,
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

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        entries = []
        for info in zf.infolist():
            path = Path(info.filename)
            if (path.is_absolute() or ".." in path.parts or "\\" in info.filename
                    or PureWindowsPath(info.filename).drive):
                raise InstallError(f"Blocked Zip Slip path entry: {info.filename}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise InstallError(f"Blocked ZIP symlink: {info.filename}")
            if not info.is_dir() and path.parts:
                entries.append((info, path.parts))

        # Only ordinary relative paths enter fresh private staging. Keep the
        # /proc/self/fd prefix intact even if the plugins directory moves.
        roots = {parts[0] for _, parts in entries}
        wrapped = len(roots) == 1 and all(len(parts) > 1 for _, parts in entries)
        # Appending ZIP tools can store a path twice, and Path folds "./x"
        # into "x". Like zipfile.getinfo, the last copy wins.
        latest = {parts[1:] if wrapped else parts: info for info, parts in entries}
        for parts, info in latest.items():
            target = dest_plugin_dir.joinpath(*parts)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            except (FileExistsError, NotADirectoryError) as exc:
                raise InstallError(f"Conflicting ZIP entries for {expected_folder_name}: {info.filename}") from exc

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


def apply_posix_ownership(
    target_dir: Path, *, requires_root: bool, paths: DeckyPaths, plugin: bool = True,
) -> None:
    """Set ownership in private staging, before exposing the tree to other processes."""
    user_ids = _resolve_decky_user_ids(paths)
    if user_ids is None:
        return
    owner = (0, 0) if requires_root else user_ids
    # Undo may restore an incomplete local install. Only protect plugin.json
    # if present. Newly downloaded plugins still require a validated manifest.
    protected = {target_dir} if plugin else set()
    manifest = target_dir / "plugin.json"

    def fail(error: OSError) -> None:
        raise error

    for root, dirs, files in os.walk(target_dir, onerror=fail):
        for name in dirs + files:
            child = Path(root) / name
            if plugin and child == manifest:
                protected.add(child)
            else:
                os.chown(child, *owner, follow_symlinks=False)
                # Undo may restore local links. chmod would follow them.
                if requires_root and not child.is_symlink():
                    # A ZIP may mark root-owned code group- or world-writable.
                    os.chmod(child, child.lstat().st_mode & 0o755)
    if plugin:
        for path in protected:
            os.chown(path, 0, 0, follow_symlinks=False)
            if not path.is_symlink():
                os.chmod(path, 0o755)
    else:
        os.chown(target_dir, *owner, follow_symlinks=False)


@contextmanager
def _install_dirs(paths: DeckyPaths) -> Iterator[tuple[Path, Path, Path]]:
    # Pin the directories on SteamOS. A rename in the user-owned homebrew
    # directory must not redirect later operations to a different tree.
    with ExitStack() as stack:
        def pin(path: Path) -> Path:
            fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            return Path(f"/proc/self/fd/{fd}")

        plugins = pin(paths.plugins_dir)
        if not trusted_directory(plugins.stat()):
            raise InstallError("Unsafe Decky plugins directory permissions.")
        private = plugins / IMPORT_STATE_DIR
        private.mkdir(mode=0o700, exist_ok=True)
        if not trusted_directory(private.lstat(), private=True):
            raise InstallError("Unsafe Decky Sync import directory.")
        yield plugins, pin(paths.all_settings_dir), private


def _staging_directory(private: Path, cleanup: ExitStack) -> Path:
    # Import and Undo may need to retain the only copy of live files if recovery fails.
    stage = Path(tempfile.mkdtemp(dir=private))

    def remove_stage() -> None:
        # A running plugin may still be using the old tree after a swap.
        # Only cleanup errors are nonfatal. Keep paths and settings out of logs.
        try:
            shutil.rmtree(stage)
        except OSError as exc:
            if decky is not None:
                decky.logger.warning(f"Could not remove private import staging directory (errno {exc.errno}).")

    cleanup.callback(remove_stage)
    return stage


def _mount_id(directory: Path) -> int:
    # Separate bind mounts can have identical st_dev but reject renames.
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
            if line.startswith("mnt_id:"):
                return int(line.split()[1])
    finally:
        os.close(fd)
    raise InstallError("Cannot verify the settings mount.")


def _check_settings_mount(settings: Path, private: Path) -> None:
    if settings.stat().st_dev != private.stat().st_dev or _mount_id(settings) != _mount_id(private):
        raise InstallError("Settings and plugins must be on the same mount for safe import and restore.")


_OPEN_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_OPEN_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _open_tree(parent: Path, name: str, kind: str) -> int | None:
    """Open parent/name as a real directory, or return None if it is missing."""
    try:
        return os.open(parent / name, _OPEN_DIR)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise InstallError(f"Expected a {kind} directory: {name}") from exc
        raise


def _iter_tree(dir_fd: int, rel: str) -> Iterator[tuple[str, os.stat_result, int | None, str | None]]:
    """Yield (path, stat, file fd, link target) without following any symlink.

    Decky user processes can rename entries in settings and non-root plugins at
    any time. Each directory and file is opened with O_NOFOLLOW relative to its
    already-open parent and checked with fstat, so a swap cannot redirect a read.
    Hardlinks are read as regular files.
    """
    yield rel, os.fstat(dir_fd), None, None
    for name in sorted(os.listdir(dir_fd)):
        child = f"{rel}/{name}" if rel else name
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            yield child, info, None, os.readlink(name, dir_fd=dir_fd)
        elif stat.S_ISDIR(info.st_mode):
            fd = _open_child(name, _OPEN_DIR, dir_fd, child)
            try:
                yield from _iter_tree(fd, child)
            finally:
                os.close(fd)
        elif stat.S_ISREG(info.st_mode):
            fd = _open_child(name, _OPEN_FILE, dir_fd, child)
            try:
                opened = os.fstat(fd)
                if not stat.S_ISREG(opened.st_mode):
                    raise InstallError(f"File changed while reading: {child}")
                yield child, opened, fd, None
            finally:
                os.close(fd)
        else:
            raise InstallError(f"Cannot back up unsupported file type: {child}")


def _open_child(name: str, flags: int, dir_fd: int, child: str) -> int:
    try:
        return os.open(name, flags, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise InstallError(f"File changed while reading: {child}") from exc
        raise


def _validate_snapshot_link(path: str) -> None:
    parts = path.split("/")
    if len(parts) == 3 and parts[0] == "plugins" and parts[2] == "plugin.json":
        raise InstallError(f"Cannot back up or restore a linked plugin.json for {parts[1]}.")


def _archive_tree(tar: tarfile.TarFile, parent: Path, name: str, prefix: str) -> bool:
    top = _open_tree(parent, name, "plugin" if prefix == "plugins" else "settings")
    if top is None:
        return False
    try:
        with closing(_iter_tree(top, f"{prefix}/{name}")) as tree:
            for rel, info, fd, link in tree:
                member = tarfile.TarInfo(rel)
                member.mode = stat.S_IMODE(info.st_mode)
                member.mtime = int(info.st_mtime)
                if link is not None:
                    _validate_snapshot_link(rel)
                    member.type, member.linkname = tarfile.SYMTYPE, link
                    tar.addfile(member)
                elif fd is None:
                    member.type = tarfile.DIRTYPE
                    tar.addfile(member)
                else:
                    member.size = info.st_size
                    tar.addfile(member, os.fdopen(fd, "rb", closefd=False))
    finally:
        os.close(top)
    return True


def destination_settings_hashes(
    paths: DeckyPaths, remote_snapshot: dict[str, Any],
) -> dict[str, dict[str, str] | None]:
    """Hash the settings folders an import would write to, including those of missing plugins.

    None marks a folder that exists but cannot be compared, such as a link.
    """
    result: dict[str, dict[str, str] | None] = {}
    for remote in remote_snapshot.get("plugins") or []:
        name = remote["folder_name"]
        folder = str(remote.get("settings_folder") or name)
        if not remote.get("settings_hashes") or portable.protected_settings(
                folder, name, remote.get("package_name"), remote.get("display_name")):
            continue
        try:
            if sanitize_folder_name(folder).lower() in SELF_PLUGIN_NAMES:
                raise InstallError("Cannot import Decky Sync settings.")
            local = paths.all_settings_dir / folder
            result[name] = compute_settings_hashes(local) if os.path.lexists(local) else {}
        except (InstallError, OSError):
            result[name] = None
    return result


def _copy_tree(parent: Path, name: str, dest: Path) -> None:
    """Copy a local settings tree into private staging, keeping links as links."""
    top = _open_tree(parent, name, "settings")
    if top is None:
        return
    modes: list[tuple[Path, int]] = []
    try:
        with closing(_iter_tree(top, "")) as tree:
            for rel, info, fd, link in tree:
                target = dest / rel if rel else dest
                if link is not None:
                    target.symlink_to(link)
                elif fd is None:
                    target.mkdir(mode=0o700)
                    modes.append((target, stat.S_IMODE(info.st_mode)))
                else:
                    with os.fdopen(fd, "rb", closefd=False) as src, target.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.chmod(target, stat.S_IMODE(info.st_mode))
    finally:
        os.close(top)
    for directory, mode in reversed(modes):
        os.chmod(directory, mode)


def _exchange_directories(staged: Path, live: Path) -> None:
    # Python's rename cannot replace a non-empty directory. SteamOS provides
    # renameat2, which leaves both directories untouched on failure.
    import ctypes

    at_fdcwd, rename_exchange = -100, 2
    renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    if renameat2(at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(live), rename_exchange) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), live.name)


def _replace_settings(staged: Path, live: Path, *, rollback: ExitStack | None = None) -> None:
    try:
        mode = live.lstat().st_mode
    except FileNotFoundError:
        staged.rename(live)
        if rollback is not None:
            rollback.callback(live.rename, staged)
        return
    if not stat.S_ISDIR(mode):
        raise InstallError(f"Expected a settings directory: {live.name}")
    # Keep the old tree in private staging until the receipt is committed.
    _exchange_directories(staged, live)
    if rollback is not None:
        rollback.callback(_replace_settings, staged, live)


def create_rollback_snapshot(
    paths: DeckyPaths,
    *,
    affected_plugins: list[str],
    affected_settings: list[str],
    remote_device_id: str,
) -> Path:
    with _install_dirs(paths) as dirs:
        _write_snapshot(dirs, affected_plugins, affected_settings, remote_device_id)
    return paths.rollback_archive_path


def _write_snapshot(
    dirs: tuple[Path, Path, Path],
    affected_plugins: list[str],
    affected_settings: list[str],
    remote_device_id: str,
    *,
    keep_previous: Path | None = None,
) -> None:
    """Replace the Undo archive. keep_previous receives the one it replaces, if any."""
    plugins, settings, private = dirs
    # Decky Sync never restores itself, so keep it out of the manifest too.
    affected_plugins = sorted(
        {name for name in affected_plugins if sanitize_folder_name(name).lower() not in SELF_PLUGIN_NAMES}
    )
    affected_settings = sorted(
        {name for name in affected_settings if sanitize_folder_name(name).lower() not in SELF_PLUGIN_NAMES}
    )
    if affected_settings:
        _check_settings_mount(settings, private)
    archive_path = private / ROLLBACK_ARCHIVE
    existed_plugins: list[str] = []
    existed_settings: list[str] = []

    def write_archive(tar: tarfile.TarFile) -> None:
        for folder in affected_plugins:
            if _archive_tree(tar, plugins, folder, "plugins"):
                existed_plugins.append(folder)
        for s_folder in affected_settings:
            if _archive_tree(tar, settings, s_folder, "settings"):
                existed_settings.append(s_folder)

        manifest = {
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "remote_device_id": remote_device_id,
            "affected_plugins": affected_plugins,
            "affected_settings": affected_settings,
            "existed_plugins": existed_plugins,
            "existed_settings": existed_settings,
        }
        manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
        info = tarfile.TarInfo(name="_rollback_manifest.json")
        info.size = len(manifest_bytes)
        tar.addfile(info, io.BytesIO(manifest_bytes))

    # Settings can contain credentials. Keep the temporary and final archive private.
    stream = tempfile.NamedTemporaryFile(dir=private, delete=False)
    try:
        with stream, tarfile.open(fileobj=stream, mode="w:gz") as tar:
            write_archive(tar)
        if keep_previous is not None and os.path.lexists(archive_path):
            # A link, not a move, so a failed replace below leaves the earlier archive in place.
            os.link(archive_path, keep_previous, follow_symlinks=False)
        os.replace(stream.name, archive_path)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def _unpack_snapshot(tar: tarfile.TarFile, stage: Path) -> dict[str, Any]:
    members = tar.getmembers()
    manifests = [m for m in members if m.name == "_rollback_manifest.json"]
    if len(manifests) != 1 or not manifests[0].isfile():
        raise InstallError("Missing or invalid rollback manifest.")
    stream = tar.extractfile(manifests[0])
    if stream is None:
        raise InstallError("Unreadable rollback manifest.")
    manifest = json.load(stream)
    allowed = set()
    for kind in ("plugins", "settings"):
        affected = manifest[f"affected_{kind}"]
        existed = manifest[f"existed_{kind}"]
        for names in (affected, existed):
            if not isinstance(names, list) or len(set(names)) != len(names):
                raise InstallError("Invalid rollback folder list.")
            for name in names:
                if sanitize_folder_name(name).lower() in SELF_PLUGIN_NAMES:
                    raise InstallError("Cannot restore Decky Sync itself.")
        if not set(existed).issubset(affected):
            raise InstallError("Inconsistent rollback folder lists.")
        allowed.update(f"{kind}/{name}" for name in existed)

    directories = set()
    files = []
    links = []
    seen = set()
    for member in members:
        if member is manifests[0]:
            continue
        parts = member.name.split("/")
        if len(parts) < 2 or any(part in ("", ".", "..") for part in parts) or member.name in seen:
            raise InstallError("Unsafe or duplicate rollback path.")
        seen.add(member.name)
        # tar.add writes each directory before its children. Require a real
        # directory at every level, including the manifest-listed root.
        if len(parts) == 2:
            if member.name not in allowed or not member.isdir():
                raise InstallError("Unexpected rollback folder.")
        elif member.name.rsplit("/", 1)[0] not in directories:
            raise InstallError("Missing rollback parent directory.")
        if member.isdir():
            directories.add(member.name)
        elif member.issym():
            _validate_snapshot_link(member.name)
            links.append(member)
            continue
        elif not member.isfile():
            raise InstallError("Unsupported rollback member.")
        files.append(member)
    if not allowed.issubset(directories):
        raise InstallError("Incomplete rollback archive.")

    tar.extractall(stage, members=files, filter="data")
    # Local links can be absolute or dangling. Never extract through one.
    for link in links:
        (stage / link.name).symlink_to(link.linkname)
    return manifest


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
    """Restore only a private snapshot created by Decky Sync."""
    with _install_dirs(paths) as dirs:
        receipt = _restore_snapshot(paths, dirs, write_receipt=write_receipt)

    restarted = False
    if trigger_restart:
        restarted = trigger_detached_decky_restart()

    return {
        "restored": True,
        "receipt": receipt,
        "restart_scheduled": restarted,
    }


def _restore_snapshot(
    paths: DeckyPaths, dirs: tuple[Path, Path, Path], *, write_receipt: bool,
) -> dict[str, Any]:
    plugins, settings, private = dirs
    archive = private / ROLLBACK_ARCHIVE
    if not archive.exists() or archive.is_symlink():
        raise InstallError("No offline rollback snapshot found.")

    with ExitStack() as cleanup:
        stage = _staging_directory(private, cleanup)
        fd = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not trusted_archive(os.fstat(fd)):
                raise InstallError("Unsafe offline rollback snapshot.")
            with tarfile.open(fileobj=stream, mode="r:gz") as tar:
                manifest = _unpack_snapshot(tar, stage)

        restore_settings = manifest["affected_settings"]
        if restore_settings:
            _check_settings_mount(settings, private)
        for folder in manifest["existed_plugins"]:
            plugin = stage / "plugins" / folder
            manifest_file = plugin / "plugin.json"
            meta = read_json_file(manifest_file, {})
            flags = meta.get("flags", []) if isinstance(meta, dict) else []
            root = isinstance(flags, list) and any(str(flag).strip().lower() == "root" for flag in flags)
            apply_posix_ownership(plugin, requires_root=root, paths=paths)
        for folder in restore_settings:
            if folder in manifest["existed_settings"]:
                apply_posix_ownership(stage / "settings" / folder, requires_root=False, paths=paths, plugin=False)

        # Move live folders aside into private staging so any failure can put
        # every earlier step back, as apply_pull_plan does.
        previous_plugins = stage / "previous-plugins"
        previous_settings = stage / "previous-settings"
        previous_plugins.mkdir()
        previous_settings.mkdir()
        rollback = ExitStack()
        try:
            for folder in manifest["affected_plugins"]:
                _move_aside(plugins / folder, previous_plugins / folder, rollback)
                if folder in manifest["existed_plugins"]:
                    restored = stage / "plugins" / folder
                    restored.rename(plugins / folder)
                    rollback.callback((plugins / folder).rename, restored)
            for folder in restore_settings:
                target = settings / folder
                if folder in manifest["existed_settings"]:
                    _replace_settings(stage / "settings" / folder, target, rollback=rollback)
                else:
                    _move_aside(target, previous_settings / folder, rollback)
            receipt = {
                "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "action": "rollback",
                "source_device_id": manifest.get("remote_device_id", ""),
                "restored_plugins": len(manifest["existed_plugins"]),
                "restored_settings": len(manifest["existed_settings"]),
                "acknowledged": False,
            }
            if write_receipt:
                atomic_write_json(paths.receipt_path, receipt)
            rollback.pop_all()
        except Exception as exc:
            try:
                rollback.close()
            except Exception as recovery_error:
                cleanup.pop_all()
                recovery_dir = paths.rollback_archive_path.parent / stage.name
                raise InstallError(
                    f"Undo failed: {exc}. Restoring the current files also failed: {recovery_error}. "
                    f"Recovery files were kept in {recovery_dir}. The offline rollback archive is still available.",
                    outcome="recovery",
                ) from exc
            raise InstallError(f"Undo failed: {exc}. The current files were kept.",
                               outcome="restored", reason=str(exc)) from exc
        if write_receipt:
            # Its files are live again. A second Undo would only overwrite newer edits.
            try:
                archive.unlink()
            except OSError as exc:
                # The receipt already marks this archive as used.
                if decky is not None:
                    decky.logger.warning(f"Could not remove the used Undo archive (errno {exc.errno}).")
    return receipt


def _move_aside(live: Path, saved: Path, rollback: ExitStack) -> None:
    # rename moves a link itself and never follows it.
    try:
        live.rename(saved)
    except FileNotFoundError:
        return
    rollback.callback(saved.rename, live)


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
        if sel.get("install_plugin") or sel.get("import_settings") or sel.get("uninstall_local") or sel.get("portable")
    ]
    # Each action is staged and applied separately, with one shared rollback backup.
    total_steps = 1 + 2 * sum(
        bool(sel.get(action))
        for sel in active_items
        for action in ("install_plugin", "import_settings", "uninstall_local", "portable")
    )
    step = 0

    affected_plugins: list[str] = []
    affected_settings: list[str] = []
    staged_plugin_roots: dict[str, bool] = {}
    staged_settings_meta: dict[str, dict[str, Any]] = {}
    uninstall_folders: list[str] = []
    imported_settings: list[str] = []
    heroic_choices: list[str] = []

    rollback: ExitStack | None = None
    resources = ExitStack()
    try:
        dirs = resources.enter_context(_install_dirs(paths))
        plugins, settings, private = dirs
        stage_cleanup = resources.enter_context(ExitStack())
        staging_root = _staging_directory(private, stage_cleanup)
        staged_plugins_dir = staging_root / "plugins"
        staged_settings_dir = staging_root / "settings"
        previous_plugins = staging_root / "previous-plugins"
        staged_plugins_dir.mkdir()
        staged_settings_dir.mkdir()
        previous_plugins.mkdir()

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
                requires_root = any(str(flag).strip().lower() == "root" for flag in flags)
                if requires_root and not remote.get("requires_root"):
                    raise InstallError(f"{folder_name} requests root access missing from the preview.")
                affected_plugins.append(folder_name)
                staged_plugin_roots[folder_name] = requires_root
                step += 1
                emit("staging", step, total_steps, f"Staged {folder_name}", folder_name)

            if sel.get("portable"):
                selected = sel["portable"]
                if (heroic_choices or not remote.get("heroic") or not remote.get("portable")
                        or not isinstance(selected, list) or any(c not in portable.CATEGORIES for c in selected)):
                    raise InstallError("Invalid Heroic selection.")
                # Never swap an active SQLite directory. Queue only the reviewed
                # choices in a separate tree, preserving earlier pending jobs.
                inbox = staged_settings_dir / portable.INBOX
                _copy_tree(settings, portable.INBOX, inbox)
                inbox.mkdir(exist_ok=True, mode=0o700)
                inbox.chmod(0o700)
                batch = secrets.token_hex(16)
                for kind in portable.KINDS:
                    doc = portable.select(kind, remote["portable"][kind], selected)
                    if doc["games"]:
                        with (inbox / f"{kind}-{batch}.json").open("xb") as stream:
                            stream.write(portable.encode(doc))
                        heroic_choices = selected
                if not heroic_choices:
                    raise InstallError("No Heroic choices available for this selection.")
                affected_settings.append(portable.INBOX)
                staged_settings_meta[portable.INBOX] = remote
                step += 1
                emit("staging", step, total_steps, "Staged Heroic choices", folder_name)

            if sel.get("import_settings"):
                settings_folder = sanitize_folder_name(
                    str(remote.get("settings_folder") or folder_name)
                )
                if portable.protected_settings(settings_folder, folder_name, remote.get("package_name"),
                                               remote.get("display_name")):
                    raise InstallError("Heroic settings are device-specific. Import portable choices instead.")
                if settings_folder.lower() in SELF_PLUGIN_NAMES:
                    raise InstallError(f"Cannot import Decky Sync settings: {settings_folder}")
                settings_blobs = remote.get("settings_blobs") or {}
                if not settings_blobs or github_client is None:
                    raise InstallError(f"No settings available for {folder_name}.")
                previous = staged_settings_meta.get(settings_folder)
                if previous is not None:
                    # Plugins can share a folder. Reuse the verified files only
                    # when both selections describe the same merge or replacement.
                    if (previous["settings_blobs"] != settings_blobs
                            or previous["settings_hashes"] != remote.get("settings_hashes")
                            or bool(previous.get("settings_complete")) != bool(remote.get("settings_complete"))):
                        raise InstallError(f"Conflicting settings for {settings_folder}. Select only one copy.")
                    total_steps -= 2  # Stage and apply this directory once.
                    continue
                dest_settings = staged_settings_dir / settings_folder
                if not remote.get("settings_complete"):
                    _copy_tree(settings, settings_folder, dest_settings)
                dest_settings.mkdir(parents=True, exist_ok=True)
                for rel_path, sha in settings_blobs.items():
                    parts = rel_path.split("/")
                    if any(part in ("", ".", "..") for part in parts):
                        raise InstallError(f"Blocked unsafe settings path: {rel_path}")
                    target_file = dest_settings
                    for part in parts:
                        target_file /= part
                        if target_file.is_symlink():
                            raise InstallError(f"Blocked linked settings path: {rel_path}")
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
        previous_archive = staging_root / ROLLBACK_ARCHIVE
        _write_snapshot(dirs, affected_plugins, affected_settings, remote_device_id,
                        keep_previous=previous_archive)
        # Reverse live changes in LIFO order without needing space to unpack the
        # archive. The protected snapshot covers a crash or a failed reversal.
        rollback = ExitStack()
        step += 1

        # Phase 3: Apply staged changes with rollback available
        installed_plugins: list[str] = []
        uninstalled_plugins: list[str] = []

        for folder_name in uninstall_folders:
            target = plugins / folder_name
            if target.exists():
                saved = previous_plugins / folder_name
                target.rename(saved)
                rollback.callback(saved.rename, target)
                uninstalled_plugins.append(folder_name)
            step = min(total_steps, step + 1)
            emit("applying", step, total_steps, f"Removed {folder_name}", folder_name)

        for folder_name, requires_root in staged_plugin_roots.items():
            src_dir = staged_plugins_dir / folder_name
            dest_dir = plugins / folder_name
            apply_posix_ownership(src_dir, requires_root=requires_root, paths=paths)
            if dest_dir.exists():
                saved = previous_plugins / folder_name
                dest_dir.rename(saved)
                rollback.callback(saved.rename, dest_dir)
            # A copy fallback would lose the ownership set in staging.
            src_dir.rename(dest_dir)
            rollback.callback(dest_dir.rename, src_dir)
            installed_plugins.append(folder_name)
            step = min(total_steps, step + 1)
            emit("applying", step, total_steps, f"Installed {folder_name}", folder_name)

        for settings_folder in staged_settings_meta:
            src_s = staged_settings_dir / settings_folder
            dest_s = settings / settings_folder
            apply_posix_ownership(src_s, requires_root=False, paths=paths, plugin=False)
            _replace_settings(src_s, dest_s, rollback=rollback)
            if settings_folder != portable.INBOX:
                imported_settings.append(settings_folder)
            step = min(total_steps, step + 1)
            message = "Queued Heroic choices" if settings_folder == portable.INBOX else f"Applied settings for {settings_folder}"
            emit("applying", step, total_steps, message, settings_folder)

        receipt = {
            "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "action": "pull",
            "source_device_id": remote_device_id,
            "source_revision": remote_snapshot.get("revision"),
            "source_display_name": remote_device.get("display_name") or remote_device_id,
            "installed_plugins": installed_plugins,
            "imported_settings": imported_settings,
            "heroic_choices": heroic_choices,
            "uninstalled_plugins": uninstalled_plugins,
            "acknowledged": False,
        }
        atomic_write_json(paths.receipt_path, receipt)
        rollback.pop_all()
    except Exception as exc:
        if rollback is None:
            raise
        try:
            rollback.close()
            # This import left nothing to undo, so offer the earlier Undo again. Keep the
            # new snapshot unless every live file was put back.
            if os.path.lexists(previous_archive):
                os.replace(previous_archive, private / ROLLBACK_ARCHIVE)
            else:
                (private / ROLLBACK_ARCHIVE).unlink()
        except Exception as recovery_error:
            # Keep files saved after the snapshot, but still close the pinned directories.
            stage_cleanup.pop_all()
            recovery_dir = paths.rollback_archive_path.parent / staging_root.name
            raise InstallError(
                f"Pull failed: {exc}. Automatic rollback failed: {recovery_error}. "
                f"Recovery files were kept in {recovery_dir}. The offline rollback archive is still available.",
                outcome="recovery",
            ) from exc
        raise InstallError(f"Pull failed: {exc}. Restored the pre-pull files.",
                           outcome="restored", reason=str(exc)) from exc
    finally:
        resources.close()

    restart_scheduled = trigger_restart and trigger_detached_decky_restart(1.2)
    return {
        "success": True,
        "receipt": receipt,
        "restart_scheduled": restart_scheduled,
    }
