from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

# Ensure this plugin's directory is importable even when Decky runs main.py directly
PLUGIN_ROOT = str(Path(__file__).resolve().parent)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

from py_modules.config import (
    DEFAULT_REPO_NAME,
    ConfigStore,
    DeckyPaths,
    atomic_write_json,
    read_json_file,
)
from py_modules.differ import compute_device_diff
from py_modules.github_client import (
    GitHubAuthError,
    GitHubClient,
    GitHubError,
    PrivateRepoRequiredError,
)
from py_modules.installer import (
    InstallError,
    apply_pull_plan,
    restore_rollback_snapshot,
    trigger_detached_decky_restart,
)
from py_modules.packager import build_device_snapshot_files, build_master_plugin_files
from py_modules.scanner import build_device_manifest, scan_local_plugins

MASTER_SOURCE_ID = "__master__"


class DeckySyncService:
    """Core backend service cleanly decoupled from Decky's runtime globals for testing."""

    def __init__(
        self,
        paths: DeckyPaths | None = None,
        github_client: GitHubClient | None = None,
        store_opener: Any = None,
        download_fn: Any = None,
        hardware_product: str | None = None,
        steamos_version: str | None = None,
        decky_version: str | None = None,
    ) -> None:
        self.paths = paths or DeckyPaths.from_env()
        self.config = ConfigStore(
            self.paths,
            hardware_product=hardware_product,
            steamos_version=steamos_version,
            decky_version=decky_version,
        )
        self.github = github_client or GitHubClient()
        self.store_opener = store_opener
        self.download_fn = download_fn
        self._pull_progress: dict[str, Any] = {
            "status": "idle",
            "phase": "idle",
            "current": 0,
            "total": 0,
            "percent": 0,
            "current_item": "",
            "message": "",
            "error": "",
            "restart_scheduled": False,
        }
        self._cached_snapshots: dict[str, dict[str, Any]] = {}

    def get_status(self) -> dict[str, Any]:
        return self.config.get_public_status()

    def update_device_config(
        self,
        *,
        device_id: str | None = None,
        display_name: str | None = None,
        store_channel: str | None = None,
        oauth_client_id: str | None = None,
        excluded_plugins: list[str] | None = None,
    ) -> dict[str, Any]:
        self.config.save_config(
            {
                "device_id": device_id,
                "display_name": display_name,
                "store_channel": store_channel,
                "oauth_client_id": oauth_client_id,
                "excluded_plugins": excluded_plugins,
            }
        )
        return self.get_status()

    def start_device_auth(self, client_id: str = "") -> dict[str, Any]:
        cfg = self.config.load_config()
        cid = (client_id or cfg.get("oauth_client_id") or "").strip()
        if client_id.strip():
            self.config.save_config({"oauth_client_id": cid})
        try:
            flow = self.github.start_device_flow(cid)
            return {"ok": True, **flow}
        except GitHubError as exc:
            return {"ok": False, "error": str(exc)}

    def poll_device_auth(self, client_id: str, device_code: str) -> dict[str, Any]:
        cfg = self.config.load_config()
        cid = (client_id or cfg.get("oauth_client_id") or "").strip()
        try:
            res = self.github.poll_device_flow(cid, device_code)
            if res.get("status") == "authorized":
                self.config.save_auth(
                    access_token=res["access_token"],
                    username=res["username"],
                    auth_mode="device_flow",
                    token_type=res.get("token_type", "bearer"),
                    avatar_url=res.get("avatar_url", ""),
                )
                return {
                    "ok": True,
                    "status": "authorized",
                    "username": res["username"],
                    "plugin_status": self.get_status(),
                }
            return {"ok": True, **res}
        except GitHubError as exc:
            return {"ok": False, "status": "error", "error": str(exc)}

    def save_pat_auth(self, token: str) -> dict[str, Any]:
        cleaned = (token or "").strip()
        if not cleaned:
            return {"ok": False, "error": "Personal Access Token cannot be empty."}
        try:
            user = self.github.get_authenticated_user(cleaned)
            self.config.save_auth(
                access_token=cleaned,
                username=user["login"],
                auth_mode="pat",
                avatar_url=user.get("avatar_url", ""),
            )
            return {
                "ok": True,
                "username": user["login"],
                "plugin_status": self.get_status(),
            }
        except GitHubError as exc:
            return {"ok": False, "error": str(exc)}

    def logout(self) -> dict[str, Any]:
        self.config.clear_auth()
        self._cached_snapshots.clear()
        return {"ok": True, "plugin_status": self.get_status()}

    def _require_auth_token(self) -> str:
        auth = self.config.load_auth()
        token = auth.get("access_token", "")
        if not token:
            raise GitHubAuthError("Not signed in to GitHub.")
        return token

    def list_private_repos(self) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            repos = self.github.list_private_repos(token)
            return {"ok": True, "repos": repos}
        except GitHubError as exc:
            return {"ok": False, "error": str(exc), "repos": []}

    def setup_repository(
        self,
        *,
        repo_name: str,
        owner: str = "",
        create_if_missing: bool = True,
    ) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            result = self.github.create_or_link_private_repo(
                token,
                repo_name=repo_name,
                owner=owner,
                create_if_missing=create_if_missing,
            )
            self.config.save_config(
                {
                    "repo_owner": result["owner"],
                    "repo_name": result["name"],
                    "repo_branch": result["default_branch"],
                    "repo_private_verified": True,
                }
            )
            return {"ok": True, "repo": result, "plugin_status": self.get_status()}
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc)}

    def scan_local_plugins(self) -> dict[str, Any]:
        cfg = self.config.load_config()
        from py_modules.scanner import fetch_store_catalog

        catalog = fetch_store_catalog(channel=cfg["store_channel"], opener=self.store_opener)
        plugins = scan_local_plugins(
            self.paths,
            store_catalog=catalog,
            store_channel=cfg["store_channel"],
        )
        manifest = build_device_manifest(
            cfg,
            hardware_product=self.config.hardware_product,
            steamos_version=self.config.steamos_version,
            decky_version=self.config.decky_version,
            plugin_count=len(plugins),
            last_pushed_at=cfg.get("last_pushed_at") or "",
        )
        return {
            "ok": True,
            "device": manifest,
            "plugins": plugins,
        }

    def push_snapshot(self, excluded_plugins: list[str] | None = None) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No private GitHub repository is linked yet."}

            effective_excluded = (
                list(excluded_plugins) if excluded_plugins is not None else list(cfg["excluded_plugins"])
            )
            if excluded_plugins is not None:
                self.config.save_config({"excluded_plugins": effective_excluded})

            scan_res = self.scan_local_plugins()
            plugins = scan_res["plugins"]
            manifest = build_device_manifest(
                cfg,
                hardware_product=self.config.hardware_product,
                steamos_version=self.config.steamos_version,
                decky_version=self.config.decky_version,
                plugin_count=len(plugins),
            )
            packaged = build_device_snapshot_files(
                manifest,
                plugins,
                self.paths,
                excluded_folders=effective_excluded,
            )
            push_res = self.github.push_device_snapshot(
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                branch=cfg["repo_branch"],
                device_id=cfg["device_id"],
                snapshot_files=packaged["files"],
                vault_file=packaged["vault_file"],
                commit_message=f"Sync {cfg['display_name']} ({cfg['device_id']})",
            )
            self.config.save_config(
                {
                    "last_pushed_at": manifest["last_pushed_at"],
                    "repo_private_verified": True,
                }
            )
            return {
                "ok": True,
                "commit_sha": push_res["commit_sha"],
                "uploaded_blobs": push_res["uploaded_blobs"],
                "reused_blobs": push_res["reused_blobs"],
                "included_count": packaged["included_count"],
                "excluded_count": packaged["excluded_count"],
                "warnings": packaged["warnings"],
                "last_pushed_at": manifest["last_pushed_at"],
                "plugin_status": self.get_status(),
            }
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc)}

    def list_remote_devices(self) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No repository configured.", "devices": []}
            devices = self.github.list_remote_devices(
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                branch=cfg["repo_branch"],
            )
            return {"ok": True, "devices": devices, "current_device_id": cfg["device_id"]}
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc), "devices": []}

    def compute_diff(self, remote_device_id: str) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No repository configured."}
            if remote_device_id == MASTER_SOURCE_ID:
                snapshot = self.github.fetch_master_snapshot(
                    token=token,
                    owner=cfg["repo_owner"],
                    repo=cfg["repo_name"],
                    branch=cfg["repo_branch"],
                )
            else:
                snapshot = self.github.fetch_remote_device_snapshot(
                    token=token,
                    owner=cfg["repo_owner"],
                    repo=cfg["repo_name"],
                    branch=cfg["repo_branch"],
                    remote_device_id=remote_device_id,
                )
            self._cached_snapshots[remote_device_id] = snapshot
            local_scan = self.scan_local_plugins()
            diff = compute_device_diff(
                local_device=local_scan["device"],
                local_plugins=local_scan["plugins"],
                remote_snapshot=snapshot,
                device_specific_plugins=(
                    cfg["device_specific_plugins"]
                    if remote_device_id == MASTER_SOURCE_ID
                    else None
                ),
            )
            return {
                "ok": True,
                "is_master": remote_device_id == MASTER_SOURCE_ID,
                "master": snapshot.get("master"),
                **diff,
            }
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc)}

    def apply_pull(
        self,
        *,
        remote_device_id: str,
        selections: list[dict[str, Any]],
        trigger_restart: bool = True,
    ) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            snapshot = self._cached_snapshots.get(remote_device_id)
            if snapshot is None:
                if remote_device_id == MASTER_SOURCE_ID:
                    snapshot = self.github.fetch_master_snapshot(
                        token=token,
                        owner=cfg["repo_owner"],
                        repo=cfg["repo_name"],
                        branch=cfg["repo_branch"],
                    )
                else:
                    snapshot = self.github.fetch_remote_device_snapshot(
                        token=token,
                        owner=cfg["repo_owner"],
                        repo=cfg["repo_name"],
                        branch=cfg["repo_branch"],
                        remote_device_id=remote_device_id,
                    )
                self._cached_snapshots[remote_device_id] = snapshot

            self._pull_progress = {
                "status": "running",
                "phase": "starting",
                "current": 0,
                "total": max(1, len(selections)),
                "percent": 0,
                "current_item": "",
                "message": "Starting sync...",
                "error": "",
                "restart_scheduled": False,
            }

            def on_progress(info: dict[str, Any]) -> None:
                self._pull_progress.update(info)

            previous_master_rev = int(cfg.get("last_synced_master_rev") or 0)
            master_rev = int((snapshot.get("master") or {}).get("revision") or 0)
            reconciles_master = False
            if remote_device_id == MASTER_SOURCE_ID and master_rev > previous_master_rev:
                local_scan = self.scan_local_plugins()
                excluded = set(cfg["device_specific_plugins"]) | set(cfg["excluded_plugins"])
                diff = compute_device_diff(
                    local_device=local_scan["device"],
                    local_plugins=local_scan["plugins"],
                    remote_snapshot=snapshot,
                )
                selected = {item["folder_name"]: item for item in selections}
                reconciles_master = True
                for item in diff["items"]:
                    folder = item["folder_name"]
                    if folder in excluded or item["status"] == "local_only":
                        continue
                    selection = selected.get(folder, {})
                    needs_install = item["status"] in ("missing_locally", "version_mismatch")
                    needs_settings = item["has_remote_settings"] and item["settings_diff"]["differs"]
                    if (
                        selection.get("uninstall_local")
                        or (needs_install and not selection.get("install_plugin"))
                        or (needs_settings and not selection.get("import_settings"))
                    ):
                        reconciles_master = False
                        break

            def record_master_revision() -> None:
                self.config.save_config({"last_synced_master_rev": master_rev})

            result = apply_pull_plan(
                paths=self.paths,
                remote_snapshot=snapshot,
                selections=selections,
                github_client=self.github,
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                progress_cb=on_progress,
                download_fn=self.download_fn,
                trigger_restart=trigger_restart,
                previous_master_rev=previous_master_rev if remote_device_id == MASTER_SOURCE_ID else None,
                on_applied=record_master_revision if reconciles_master else None,
            )
            self._pull_progress = {
                "status": "completed",
                "phase": "done",
                "current": self._pull_progress.get("total", 1),
                "total": self._pull_progress.get("total", 1),
                "percent": 100,
                "current_item": "",
                "message": (
                    "Restarting Decky Loader..."
                    if result["restart_scheduled"]
                    else "Sync applied cleanly."
                ),
                "error": "",
                "restart_scheduled": result["restart_scheduled"],
                "receipt": result["receipt"],
            }
            return {"ok": True, **result}
        except (InstallError, PrivateRepoRequiredError, GitHubError, Exception) as exc:
            self._pull_progress = {
                "status": "failed",
                "phase": "error",
                "current": 0,
                "total": 1,
                "percent": 0,
                "current_item": "",
                "message": str(exc),
                "error": str(exc),
                "restart_scheduled": False,
            }
            return {"ok": False, "error": str(exc)}

    def get_pull_progress(self) -> dict[str, Any]:
        return dict(self._pull_progress)

    def undo_last_pull(self, trigger_restart: bool = True) -> dict[str, Any]:
        try:
            res = restore_rollback_snapshot(self.paths)
            previous_rev = res.pop("previous_master_rev")
            if res["receipt"]["source_device_id"] == MASTER_SOURCE_ID:
                current_rev = int(self.config.load_config().get("last_synced_master_rev") or 0)
                self.config.save_config({"last_synced_master_rev": min(current_rev, previous_rev or 0)})
            res["restart_scheduled"] = trigger_restart and trigger_detached_decky_restart()
            return {"ok": True, **res}
        except (InstallError, Exception) as exc:
            return {"ok": False, "error": str(exc)}

    def acknowledge_pull_receipt(self) -> dict[str, Any]:
        receipt = read_json_file(self.paths.receipt_path, None)
        if isinstance(receipt, dict):
            receipt["acknowledged"] = True
            atomic_write_json(self.paths.receipt_path, receipt)
        return {"ok": True}

    def quick_connect_pat(
        self,
        token: str,
        repo_name: str = DEFAULT_REPO_NAME,
    ) -> dict[str, Any]:
        cleaned = (token or "").strip()
        target_repo = (repo_name or DEFAULT_REPO_NAME).strip() or DEFAULT_REPO_NAME
        if not cleaned:
            return {"ok": False, "error": "Personal Access Token cannot be empty."}
        try:
            user = self.github.get_authenticated_user(cleaned)
            repo_res = self.github.create_or_link_private_repo(
                cleaned,
                repo_name=target_repo,
                owner="",
                create_if_missing=True,
            )
            self.config.save_auth(
                access_token=cleaned,
                username=user["login"],
                auth_mode="pat",
                avatar_url=user.get("avatar_url", ""),
            )
            self.config.save_config(
                {
                    "repo_owner": repo_res["owner"],
                    "repo_name": repo_res["name"],
                    "repo_branch": repo_res["default_branch"],
                    "repo_private_verified": True,
                }
            )
            return {
                "ok": True,
                "username": user["login"],
                "repo": repo_res,
                "plugin_status": self.get_status(),
            }
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc)}

    def import_token_from_file(
        self,
        file_path: str = "",
        repo_name: str = DEFAULT_REPO_NAME,
    ) -> dict[str, Any]:
        candidates: list[Path]
        if (file_path or "").strip():
            candidates = [Path(file_path.strip())]
        else:
            candidates = [
                self.paths.user_home / "Downloads" / "decky-sync-token.txt",
                self.paths.user_home / "Desktop" / "decky-sync-token.txt",
            ]

        chosen: Path | None = next((p for p in candidates if p.is_file()), None)
        if chosen is None:
            searched = ", ".join(str(p) for p in candidates)
            return {
                "ok": False,
                "error": f"Token file not found. Checked: {searched}",
            }

        try:
            lines = [
                ln.strip()
                for ln in chosen.read_text(encoding="utf-8", errors="ignore").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
        except OSError as exc:
            return {"ok": False, "error": f"Unable to read token file {chosen}: {exc}"}

        if not lines:
            return {"ok": False, "error": f"No token found inside {chosen.name}."}

        res = self.quick_connect_pat(lines[0], repo_name=repo_name)
        if res.get("ok"):
            res["imported_from"] = str(chosen)
        return res

    def set_device_specific_plugins(self, folders: list[str]) -> dict[str, Any]:
        cleaned = sorted({str(f).strip() for f in (folders or []) if str(f).strip()})
        self.config.save_config({"device_specific_plugins": cleaned})
        return {"ok": True, "plugin_status": self.get_status()}

    def _format_master_status(
        self, master_manifest: dict[str, Any] | None, local_rev: int
    ) -> dict[str, Any]:
        if not master_manifest:
            return {
                "ok": True,
                "exists": False,
                "revision": 0,
                "local_rev": local_rev,
                "is_behind": False,
                "ahead_by": 0,
                "updated_at": "",
                "last_published_by_id": "",
                "last_published_by_name": "",
                "plugin_count": 0,
                "publish_log": [],
            }
        remote_rev = int(master_manifest.get("revision") or 0)
        is_behind = remote_rev > local_rev
        return {
            "ok": True,
            "exists": True,
            "revision": remote_rev,
            "local_rev": local_rev,
            "is_behind": is_behind,
            "ahead_by": max(0, remote_rev - local_rev),
            "updated_at": str(master_manifest.get("updated_at") or ""),
            "last_published_by_id": str(master_manifest.get("last_published_by_id") or ""),
            "last_published_by_name": str(master_manifest.get("last_published_by_name") or ""),
            "plugin_count": int(master_manifest.get("plugin_count") or 0),
            "publish_log": list(master_manifest.get("publish_log") or []),
        }

    def get_master_status(self) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No private repository configured."}
            manifest = self.github.get_master_manifest(
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                branch=cfg["repo_branch"],
            )
            return self._format_master_status(
                manifest, int(cfg.get("last_synced_master_rev") or 0)
            )
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc)}

    def publish_to_master(
        self,
        *,
        selected_plugins: list[str] | None = None,
        remove_from_master: list[str] | None = None,
        mode: str = "merge",
        allow_behind: bool = False,
        also_backup_device: bool = True,
    ) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No private GitHub repository is linked yet."}

            effective_mode = mode if mode in ("merge", "replace") else "merge"
            scan_res = self.scan_local_plugins()
            plugins = scan_res["plugins"]

            if selected_plugins is None:
                pinned = set(cfg["device_specific_plugins"]) | set(cfg["excluded_plugins"])
                chosen_folders = [
                    p["folder_name"] for p in plugins if p["folder_name"] not in pinned
                ]
            else:
                chosen_folders = list(selected_plugins)

            master_pkg = build_master_plugin_files(
                plugins,
                self.paths,
                included_folders=chosen_folders,
            )

            warnings = list(master_pkg["warnings"])
            device_files: dict[str, bytes] | None = None
            vault_file = master_pkg["vault_file"]

            from datetime import datetime, timezone

            now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            local_rev = int(cfg.get("last_synced_master_rev") or 0)

            if also_backup_device:
                manifest = build_device_manifest(
                    cfg,
                    hardware_product=self.config.hardware_product,
                    steamos_version=self.config.steamos_version,
                    decky_version=self.config.decky_version,
                    plugin_count=len(plugins),
                    last_pushed_at=now_ts,
                )
                dev_pkg = build_device_snapshot_files(
                    manifest,
                    plugins,
                    self.paths,
                    excluded_folders=cfg["excluded_plugins"],
                )
                device_files = dev_pkg["files"]
                warnings.extend(dev_pkg["warnings"])

            pub_res = self.github.publish_to_master(
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                branch=cfg["repo_branch"],
                device_id=cfg["device_id"],
                display_name=cfg["display_name"],
                master_plugin_files=master_pkg["files"],
                published_folders=master_pkg["published_folders"],
                remove_from_master=remove_from_master,
                mode=effective_mode,
                expected_master_rev=local_rev,
                allow_behind=allow_behind,
                device_snapshot_files=device_files,
                vault_file=vault_file,
                published_at=now_ts,
            )

            if not pub_res.get("ok"):
                return {
                    "ok": False,
                    "behind": bool(pub_res.get("behind")),
                    "master_status": self._format_master_status(pub_res.get("master"), local_rev),
                    "error": (
                        "Shared Master has newer updates from another device. "
                        "Pull from Master first or confirm Selective Merge."
                    ),
                }

            new_rev = int(pub_res["revision"])
            updates: dict[str, Any] = {
                "last_synced_master_rev": new_rev,
                "repo_private_verified": True,
            }
            if also_backup_device:
                updates["last_pushed_at"] = now_ts
            self.config.save_config(updates)
            self._cached_snapshots.pop(MASTER_SOURCE_ID, None)

            return {
                "ok": True,
                "revision": new_rev,
                "commit_sha": pub_res["commit_sha"],
                "uploaded_blobs": pub_res["uploaded_blobs"],
                "reused_blobs": pub_res["reused_blobs"],
                "published_count": len(master_pkg["published_folders"]),
                "warnings": warnings,
                "master_status": self._format_master_status(pub_res["master"], new_rev),
                "plugin_status": self.get_status(),
            }
        except (PrivateRepoRequiredError, GitHubError) as exc:
            return {"ok": False, "error": str(exc)}


class Plugin:
    """Decky Loader v3+ RPC entry point."""

    def __init__(self) -> None:
        self._service: DeckySyncService | None = None
        self._pull_task: asyncio.Task[dict[str, Any]] | None = None

    def _svc(self) -> DeckySyncService:
        if self._service is None:
            self._service = DeckySyncService()
        return self._service

    async def _main(self) -> None:
        self._service = DeckySyncService()

    async def _unload(self) -> None:
        if self._pull_task and not self._pull_task.done():
            self._pull_task.cancel()

    async def get_status(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().get_status)

    async def update_device_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        payload = updates if isinstance(updates, dict) else {}
        return await asyncio.to_thread(
            self._svc().update_device_config,
            device_id=payload.get("device_id"),
            display_name=payload.get("display_name"),
            store_channel=payload.get("store_channel"),
            oauth_client_id=payload.get("oauth_client_id"),
            excluded_plugins=payload.get("excluded_plugins"),
        )

    async def start_device_auth(self, client_id: str = "") -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().start_device_auth, client_id)

    async def poll_device_auth(self, client_id: str, device_code: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().poll_device_auth, client_id, device_code)

    async def save_pat_auth(self, token: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().save_pat_auth, token)

    async def logout(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().logout)

    async def list_private_repos(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().list_private_repos)

    async def setup_repository(
        self,
        repo_name: str,
        owner: str = "",
        create_if_missing: bool = True,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._svc().setup_repository,
            repo_name=repo_name,
            owner=owner,
            create_if_missing=create_if_missing,
        )

    async def scan_local_plugins(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().scan_local_plugins)

    async def push_snapshot(self, excluded_plugins: list[str] | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().push_snapshot, excluded_plugins)

    async def list_remote_devices(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().list_remote_devices)

    async def compute_diff(self, remote_device_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().compute_diff, remote_device_id)

    async def start_pull(
        self,
        remote_device_id: str,
        selections: list[dict[str, Any]],
        trigger_restart: bool = True,
    ) -> dict[str, Any]:
        if self._pull_task and not self._pull_task.done():
            return {"ok": False, "error": "A sync operation is already running."}

        svc = self._svc()
        svc._pull_progress = {
            "status": "running",
            "phase": "queued",
            "current": 0,
            "total": max(1, len(selections)),
            "percent": 0,
            "current_item": "",
            "message": "Preparing sync...",
            "error": "",
            "restart_scheduled": False,
        }
        self._pull_task = asyncio.create_task(
            asyncio.to_thread(
                svc.apply_pull,
                remote_device_id=remote_device_id,
                selections=selections,
                trigger_restart=trigger_restart,
            )
        )
        return {"ok": True, "started": True}

    async def get_pull_progress(self) -> dict[str, Any]:
        return self._svc().get_pull_progress()

    async def undo_last_pull(self, trigger_restart: bool = True) -> dict[str, Any]:
        if self._pull_task and not self._pull_task.done():
            return {"ok": False, "error": "A sync operation is already running."}
        return await asyncio.to_thread(self._svc().undo_last_pull, trigger_restart)

    async def acknowledge_pull_receipt(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().acknowledge_pull_receipt)

    async def quick_connect_pat(
        self,
        token: str,
        repo_name: str = DEFAULT_REPO_NAME,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().quick_connect_pat, token, repo_name)

    async def import_token_from_file(
        self,
        file_path: str = "",
        repo_name: str = DEFAULT_REPO_NAME,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().import_token_from_file, file_path, repo_name)

    async def get_master_status(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().get_master_status)

    async def set_device_specific_plugins(self, folders: list[str]) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().set_device_specific_plugins, folders)

    async def publish_to_master(
        self,
        selected_plugins: list[str] | None = None,
        remove_from_master: list[str] | None = None,
        mode: str = "merge",
        allow_behind: bool = False,
        also_backup_device: bool = True,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._svc().publish_to_master,
            selected_plugins=selected_plugins,
            remove_from_master=remove_from_master,
            mode=mode,
            allow_behind=allow_behind,
            also_backup_device=also_backup_device,
        )
