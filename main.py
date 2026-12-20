from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path
from typing import Any

# Ensure this plugin's directory is importable even when Decky runs main.py directly
PLUGIN_ROOT = str(Path(__file__).resolve().parent)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

from py_modules import portable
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
from py_modules.packager import build_device_snapshot_files
from py_modules.scanner import build_device_manifest, scan_local_plugins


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
        self._backup_lock = threading.Lock()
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
        self._preview: tuple[tuple[str, str, str, str], dict[str, Any]] | None = None

    @staticmethod
    def _preview_key(cfg: dict[str, Any], device_id: str) -> tuple[str, str, str, str]:
        return cfg["repo_owner"], cfg["repo_name"], cfg["repo_branch"], device_id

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
        self._preview = None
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

    def push_snapshot(self, excluded_plugins: list[str] | None = None, heroic: dict | None = None) -> dict[str, Any]:
        # Quick Access may have been closed and reopened while a worker is uploading.
        if not self._backup_lock.acquire(blocking=False):
            return {"ok": False, "error": "A backup is already running on this device."}
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No private GitHub repository is linked yet."}

            effective_excluded = (
                list(excluded_plugins) if excluded_plugins is not None else list(cfg["excluded_plugins"])
            )
            if excluded_plugins is None and cfg["include_heroic"] and heroic is None:
                raise ValueError("Heroic export unavailable. Review your backup selections.")

            scan_res = self.scan_local_plugins()
            plugins = scan_res["plugins"]
            if not plugins:
                return {"ok": False, "error": "No plugins found. The existing device backup was left unchanged."}
            manifest = build_device_manifest(
                cfg,
                hardware_product=self.config.hardware_product,
                steamos_version=self.config.steamos_version,
                decky_version=self.config.decky_version,
                plugin_count=len(plugins),
            )
            if heroic is not None:
                if not isinstance(heroic, dict):
                    raise ValueError("Invalid Heroic export.")
                providers = [p for p in plugins if p.get("heroic") and p["folder_name"] not in effective_excluded]
                if len(providers) != 1:
                    raise ValueError("Select one Heroic Integration plugin to include its library data.")
                providers[0]["portable"] = heroic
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
                    "excluded_plugins": effective_excluded,
                    "include_heroic": heroic is not None,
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
        except (GitHubError, OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self._backup_lock.release()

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

    def compute_diff(self, remote_device_id: str, heroic: dict | None = None) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No repository configured."}
            snapshot = self.github.fetch_remote_device_snapshot(
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                branch=cfg["repo_branch"],
                remote_device_id=remote_device_id,
            )
            local_scan = self.scan_local_plugins()
            if isinstance(heroic, dict):
                for plugin in local_scan["plugins"]:
                    if plugin.get("heroic"):
                        plugin["portable"] = {k: portable.select(k, heroic.get(k)) for k in portable.KINDS}
            diff = compute_device_diff(
                local_device=local_scan["device"],
                local_plugins=local_scan["plugins"],
                remote_snapshot=snapshot,
            )
            self._preview = (self._preview_key(cfg, remote_device_id), snapshot)
            return {"ok": True, **diff}
        except (GitHubError, OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    def apply_pull(
        self,
        *,
        remote_device_id: str,
        selections: list[dict[str, Any]],
        trigger_restart: bool = True,
        require_preview: bool = False,
    ) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            preview = self._preview
            if preview and preview[0] == self._preview_key(cfg, remote_device_id):
                self.github.assert_private_repo(token, cfg["repo_owner"], cfg["repo_name"])
                snapshot = preview[1]
            elif require_preview:
                raise InstallError("The vault or preview changed. Reopen the import wizard to review it again.")
            else:
                snapshot = self.github.fetch_remote_device_snapshot(
                    token=token,
                    owner=cfg["repo_owner"],
                    repo=cfg["repo_name"],
                    branch=cfg["repo_branch"],
                    remote_device_id=remote_device_id,
                )

            self._pull_progress = {
                "status": "running",
                "phase": "starting",
                "current": 0,
                "total": max(1, len(selections)),
                "percent": 0,
                "current_item": "",
                "message": "Starting import...",
                "error": "",
                "restart_scheduled": False,
            }

            def on_progress(info: dict[str, Any]) -> None:
                self._pull_progress.update(info)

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
                    else "Import applied cleanly."
                ),
                "error": "",
                "restart_scheduled": result["restart_scheduled"],
                "receipt": result["receipt"],
            }
            return {"ok": True, **result}
        except Exception as exc:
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

    async def push_snapshot(self, excluded_plugins: list[str] | None = None, heroic: dict | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().push_snapshot, excluded_plugins, heroic)

    async def list_remote_devices(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().list_remote_devices)

    async def compute_diff(self, remote_device_id: str, heroic: dict | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().compute_diff, remote_device_id, heroic)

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
                require_preview=True,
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
