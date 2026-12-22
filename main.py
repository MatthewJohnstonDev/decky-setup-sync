from __future__ import annotations

import asyncio
import secrets
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Ensure this plugin's directory is importable even when Decky runs main.py directly
PLUGIN_ROOT = str(Path(__file__).resolve().parent)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

from py_modules import portable, schedule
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
    PreviewChangedError,
    apply_pull_plan,
    destination_settings_hashes,
    restore_rollback_snapshot,
    trigger_detached_decky_restart,
)
from py_modules.packager import build_device_snapshot_files
from py_modules.scanner import build_device_manifest, fetch_store_catalog, scan_local_plugins

try:
    import decky
except ImportError:  # Tests run outside Decky Loader.
    decky = None


HISTORY_PAGE_SIZE = 5
DeviceKey = tuple[str, str, str, str]


class BackupHistory:
    def __init__(self, device: DeviceKey) -> None:
        self.device = device
        self.trees: dict[str, str] = {}
        self.next_cursor: str | None = None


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
        self._operation_lock = threading.Lock()
        self._automatic_running = False
        self.stopping = threading.Event()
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
        self._failure: dict[str, Any] | None = None
        self._history: BackupHistory | None = None
        self._preview: tuple[DeviceKey, str | None, dict[str, Any]] | None = None

    @staticmethod
    def _device_key(cfg: dict[str, Any], device_id: str) -> DeviceKey:
        return cfg["repo_owner"], cfg["repo_name"], cfg["repo_branch"], device_id

    def get_status(self) -> dict[str, Any]:
        status = self.config.get_public_status()
        if self._automatic_running:
            status["backup_message"] = "Automatic backup in progress…"
        elif (status["automatic"]["enabled"] and not status["backup_review"] and status["next_check"] is not None
              and status["next_check"] <= time.time()
              and status["automatic"]["power_only"] and not schedule.external_power()):
            status["backup_message"] = "Waiting for external power."
        progress = self._pull_progress
        running = progress["status"] == "running"
        status["import_running"] = (
            {"operation": progress.get("operation", "import"), "percent": progress["percent"]} if running else None
        )
        # Show recovery instructions after any newer failure is dismissed, even across restarts.
        saved = self._failure or read_json_file(self.paths.recovery_path, None)
        valid = isinstance(saved, dict) and all(isinstance(saved.get(k), str) for k in ("operation", "outcome", "error"))
        status["failure"] = saved if valid and not running else None
        return status

    def _record_failure(self, operation: str, exc: Exception) -> dict[str, Any]:
        """Keep a failed import or Undo visible until dismissed, wherever the user is."""
        outcome = getattr(exc, "outcome", "unchanged")
        failure = {
            "operation": operation,
            "outcome": outcome,
            "error": getattr(exc, "reason", "") or str(exc),
            "stale": isinstance(exc, PreviewChangedError),
            "failed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self._failure = failure
        if outcome == "recovery":
            try:
                atomic_write_json(self.paths.recovery_path, failure)
                self._failure = None
            except OSError:
                pass  # The disk may be full. Keep it in memory instead.
        return failure

    def dismiss_failure(self, outcome: str) -> dict[str, Any]:
        """Dismiss only the kind of failure the user saw. Recovery steps may be waiting behind it."""
        if self._failure and self._failure["outcome"] == outcome:
            self._failure = None
        elif outcome == "recovery":
            self.paths.recovery_path.unlink(missing_ok=True)
        return self.get_status()

    def update_device_config(
        self,
        *,
        device_id: str | None = None,
        display_name: str | None = None,
        oauth_client_id: str | None = None,
        excluded_plugins: list[str] | None = None,
        include_heroic: bool | None = None,
        automatic: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.config.save_config(
            {
                "device_id": device_id,
                "display_name": display_name,
                "oauth_client_id": oauth_client_id,
                "excluded_plugins": excluded_plugins,
                "include_heroic": include_heroic,
                **({"automatic": automatic} if automatic is not None else {}),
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
        self._history = None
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
        except (PrivateRepoRequiredError, GitHubError, OSError) as exc:
            return {"ok": False, "error": str(exc)}

    def scan_local_plugins(self, *, strict: bool = False) -> dict[str, Any]:
        cfg = self.config.load_config()
        catalog = fetch_store_catalog(opener=self.store_opener)
        if strict and not catalog:
            raise schedule.BackupDeferred("Store catalog unavailable. Check your connection.")
        plugins = scan_local_plugins(
            self.paths,
            strict=strict,
            store_catalog=catalog,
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
        if not self._operation_lock.acquire(blocking=False):
            return {"ok": False, "error": "A backup, import or restore is already running."}
        try:
            return self._push(self.config.load_config(), excluded_plugins, heroic, automatic=False)
        except (GitHubError, OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self._operation_lock.release()

    def run_due_backup(self, export_heroic: Callable[[], dict | None]) -> str | None:
        """Run one due check on a worker thread. Return only a safe notification, if requested."""
        cfg = self.config.load_config()
        prefs = cfg["automatic"]
        due = schedule.next_check(cfg)
        if (self.stopping.is_set() or not prefs["enabled"] or not cfg["repo_private_verified"]
                or due is None or due > time.time()
                or (prefs["power_only"] and not schedule.external_power())
                or not self._operation_lock.acquire(blocking=False)):
            return None
        try:
            if self.config.load_config() != cfg or not self.config.load_auth()["access_token"]:
                return None
            self._automatic_running = True
            review = False
            missing: list[str] = []
            try:
                if cfg["config_reset"]:
                    # The exclusions were lost, so an upload could include plugins left out on purpose.
                    raise schedule.BackupDeferred(
                        "Saved settings were reset. Check Plugins to back up and Device name and folder in Settings, "
                        "then back up manually.", review=True)
                heroic = export_heroic() if cfg["include_heroic"] else None
                if cfg["include_heroic"] and not heroic:
                    raise schedule.BackupDeferred("Heroic export unavailable. Check Heroic Integration.")
                result = self._push(cfg, None, heroic, automatic=True)
                if result.get("cancelled") or result.get("unchanged"):
                    return None
                if result["ok"]:
                    return "Automatic backup complete." if prefs["notify_success"] else None
                message = "No plugins found. Review backup selections."
            except schedule.BackupDeferred as exc:
                message = str(exc)
                review, missing = exc.review, exc.missing
            except (GitHubAuthError, PrivateRepoRequiredError):
                message = "Check GitHub sign-in and private vault access."
            except GitHubError:
                message = "Could not update the vault. Check your connection and device folder."
            except Exception:
                # Never put raw plugin paths, exports, credentials or HTTP bodies into notifications.
                message = "Automatic backup failed. Try a manual backup for details."

            if not self.stopping.is_set() and self.config.load_config() == cfg:
                failures = cfg["backup_state"].get("failures", 0)
                delay = min(3600, 300 * 2 ** min(failures, 4))
                self.config.record_backup(cfg, {"backup_state": {
                    **cfg["backup_state"],
                    "review": review,
                    "missing": missing,
                    "failures": failures + 1, "retry_at": int(time.time()) + delay, "message": message,
                }})
                if not failures and prefs["notify_failure"]:
                    return message
            return None
        finally:
            self._automatic_running = False
            self._operation_lock.release()

    def _push(self, cfg: dict[str, Any], excluded_plugins: list[str] | None, heroic: dict | None,
              *, automatic: bool) -> dict[str, Any]:
        token = self._require_auth_token()
        if not (cfg["repo_owner"] and cfg["repo_name"]):
            return {"ok": False, "error": "No private GitHub repository is linked yet."}

        effective_excluded = (
            list(excluded_plugins) if excluded_plugins is not None else list(cfg["excluded_plugins"])
        )
        if excluded_plugins is None and cfg["include_heroic"] and heroic is None:
            raise ValueError("Heroic export unavailable. Review your backup selections.")

        scan_res = self.scan_local_plugins(strict=automatic)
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
            automatic=automatic,
        )
        if automatic:
            if not packaged["included_count"] or packaged["warnings"]:
                raise schedule.BackupDeferred("Incomplete backup. Review the selected plugins.")
            if (self.stopping.is_set() or self.config.load_config() != cfg
                    or (cfg["automatic"]["power_only"] and not schedule.external_power())):
                return {"cancelled": True}
        elif not packaged["included_count"]:
            return {"ok": False, "error": "Select at least one plugin to back up. "
                                          "The existing device backup was left unchanged."}
        # Closing Quick Access never forces a timestamp-only commit or postpones a
        # scheduled check when nothing changed. A due schedule covers both triggers.
        qam_only = automatic and (
            cfg["automatic"]["trigger"] == "qam" or schedule.scheduled_check(cfg) > time.time()
        )
        push_res = self.github.push_device_snapshot(
            token=token,
            previous_backup=cfg["last_pushed_at"] if automatic else None,
            previous_digest=cfg["device_digest"],
            changes_only=automatic and (qam_only or cfg["automatic"]["changes_only"]),
            check_local_first=qam_only,
            excluded_folders=effective_excluded,
            owner=cfg["repo_owner"],
            repo=cfg["repo_name"],
            branch=cfg["repo_branch"],
            device_id=cfg["device_id"],
            snapshot_files=packaged["files"],
            vault_file=packaged["vault_file"],
            commit_message=f"Sync {cfg['display_name']} ({cfg['device_id']})",
        )
        if push_res.get("unchanged"):
            checked_at = cfg["backup_state"].get("checked_at", 0) if qam_only else int(time.time())
            self.config.record_backup(cfg, {
                "device_digest": push_res["device_digest"],
                # Menu checks count for the UI but must not move a scheduled deadline.
                "backup_state": {"checked_at": checked_at, "observed_at": int(time.time()),
                                 "message": "No changes found."},
                "last_backup_count": packaged["included_count"],
            })
            return {"ok": True, "unchanged": True}
        self.config.record_backup(
            cfg, {
                "backup_state": {},
                "device_digest": push_res["device_digest"],
                "last_pushed_at": manifest["last_pushed_at"],
                "last_backup_count": packaged["included_count"],
                "last_backup_warnings": len(packaged["warnings"]),
                "excluded_plugins": effective_excluded,
                "include_heroic": heroic is not None,
                "repo_private_verified": True,
                "config_reset": False,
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

    def list_backup_history(self, cursor: str | None = None) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                raise GitHubError("No repository configured.")
            key = self._device_key(cfg, cfg["device_id"])
            if cursor is None:
                history = BackupHistory(key)
            else:
                history = self._history
                if not history or history.device != key or cursor != history.next_cursor:
                    raise GitHubError("Backup history changed. Reopen History.")
            # Start the next page at the first unseen commit, even if newer backups arrive.
            rows = self.github.list_device_versions(
                token=token, owner=cfg["repo_owner"], repo=cfg["repo_name"],
                ref=cursor or cfg["repo_branch"], device_id=cfg["device_id"], limit=HISTORY_PAGE_SIZE + 1,
            )
            history.next_cursor = rows[HISTORY_PAGE_SIZE]["revision"] if len(rows) > HISTORY_PAGE_SIZE else None
            page = rows[:HISTORY_PAGE_SIZE]
            history.trees.update({row["revision"]: row["tree"] for row in page})
            # Only now, so versions already on screen stay reviewable after a failed refresh.
            self._history = history
            return {
                "ok": True, "next_cursor": history.next_cursor,
                "versions": [{"revision": row["revision"], "date": row["date"]} for row in page],
            }
        except GitHubError as exc:
            return {"ok": False, "error": str(exc), "versions": []}

    def compute_diff(
        self, remote_device_id: str, heroic: dict | None = None, revision: str | None = None,
    ) -> dict[str, Any]:
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            if not (cfg["repo_owner"] and cfg["repo_name"]):
                return {"ok": False, "error": "No repository configured."}
            key = self._device_key(cfg, remote_device_id)
            tree = None
            if revision is not None:
                history = self._history
                if (remote_device_id != cfg["device_id"] or not history or history.device != key
                        or not isinstance(revision, str) or revision not in history.trees):
                    raise GitHubError("Select a version from this device’s History again.")
                tree = history.trees[revision]
            snapshot = self.github.fetch_remote_device_snapshot(
                token=token,
                owner=cfg["repo_owner"],
                repo=cfg["repo_name"],
                branch=cfg["repo_branch"],
                remote_device_id=remote_device_id,
                root_tree_sha=tree,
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
                destination_hashes=destination_settings_hashes(self.paths, snapshot),
            )
            self._preview = (key, revision, snapshot)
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
        revision: str | None = None,
    ) -> dict[str, Any]:
        operation = "restore" if revision else "import"
        if not self._operation_lock.acquire(blocking=False):
            error = "A backup, import or restore is already running."
            self._pull_progress.update(status="failed", error=error, message=error,
                                       failure=self._record_failure(operation, InstallError(error)))
            return {"ok": False, "error": error}
        self._failure = None
        try:
            token = self._require_auth_token()
            cfg = self.config.load_config()
            preview = self._preview
            if revision is not None and remote_device_id != cfg["device_id"]:
                raise PreviewChangedError("The device changed. Reopen History.")
            if preview and preview[:2] == (self._device_key(cfg, remote_device_id), revision):
                self.github.assert_private_repo(token, cfg["repo_owner"], cfg["repo_name"])
                snapshot = preview[2]
            elif require_preview or revision is not None:
                raise PreviewChangedError("The vault or preview changed. Reopen the import wizard to review it again.")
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
                "operation": operation,
                "phase": "starting",
                "current": 0,
                "total": max(1, len(selections)),
                "percent": 0,
                "current_item": "",
                "message": "Starting restore..." if revision else "Starting import...",
                "error": "",
                "restart_scheduled": False,
            }

            def on_progress(info: dict[str, Any]) -> None:
                self._pull_progress.update(info)

            result = apply_pull_plan(
                paths=self.paths,
                remote_snapshot={**snapshot, "revision": revision},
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
                    else "Restore complete." if revision else "Import applied cleanly."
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
                "failure": self._record_failure(operation, exc),
            }
            return {"ok": False, "error": str(exc)}
        finally:
            self._operation_lock.release()

    def get_pull_progress(self) -> dict[str, Any]:
        return dict(self._pull_progress)

    def undo_last_pull(self, trigger_restart: bool = True) -> dict[str, Any]:
        if not self._operation_lock.acquire(blocking=False):
            return {"ok": False, "error": "A backup, import or restore is already running."}
        try:
            self._failure = None
            res = restore_rollback_snapshot(self.paths)
            res["restart_scheduled"] = trigger_restart and trigger_detached_decky_restart()
            return {"ok": True, **res}
        except Exception as exc:
            self._record_failure("undo", exc)
            return {"ok": False, "error": str(exc)}
        finally:
            self._operation_lock.release()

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
        except (PrivateRepoRequiredError, GitHubError, OSError) as exc:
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
        self._scheduler: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._heroic_request: tuple[str, asyncio.Future[dict | None]] | None = None
        self._pull_task: asyncio.Task[dict[str, Any]] | None = None

    def _svc(self) -> DeckySyncService:
        if self._service is None:
            self._service = DeckySyncService()
        return self._service

    async def _main(self) -> None:
        self._service = DeckySyncService()
        self._scheduler = asyncio.create_task(self._backup_loop())

    async def _request_heroic(self) -> dict | None:
        import decky

        request_id = secrets.token_hex(16)
        reply = asyncio.get_running_loop().create_future()
        self._heroic_request = (request_id, reply)
        try:
            await decky.emit("automatic_heroic", request_id)
            return await asyncio.wait_for(reply, timeout=45)
        except TimeoutError:
            return None
        finally:
            self._heroic_request = None

    async def submit_heroic_export(self, request_id: str, data: dict | None) -> None:
        pending = self._heroic_request
        if pending and pending[0] == request_id and not pending[1].done():
            pending[1].set_result(data)

    async def _backup_loop(self) -> None:
        import decky

        loop = asyncio.get_running_loop()

        def export_heroic() -> dict | None:
            return asyncio.run_coroutine_threadsafe(self._request_heroic(), loop).result(timeout=50)

        while True:
            self._wake.clear()
            try:
                notice = await asyncio.to_thread(self._svc().run_due_backup, export_heroic)
                if notice:
                    await decky.emit("automatic_notice", notice)
            except Exception:
                decky.logger.warning("Automatic backup check unavailable. Will retry.")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=60)
            except TimeoutError:
                pass

    async def _unload(self) -> None:
        if self._service:
            self._service.stopping.set()
        if self._scheduler:
            self._scheduler.cancel()
            await asyncio.gather(self._scheduler, return_exceptions=True)
        if self._heroic_request:
            await self.submit_heroic_export(self._heroic_request[0], None)
        if self._pull_task and not self._pull_task.done():
            self._pull_task.cancel()

    async def get_status(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().get_status)

    async def update_device_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        payload = updates if isinstance(updates, dict) else {}
        result = await asyncio.to_thread(
            self._svc().update_device_config,
            device_id=payload.get("device_id"),
            display_name=payload.get("display_name"),
            oauth_client_id=payload.get("oauth_client_id"),
            excluded_plugins=payload.get("excluded_plugins"),
            include_heroic=payload.get("include_heroic"),
            automatic=payload.get("automatic"),
        )
        if "automatic" in payload:
            self._wake.set()
        return result

    async def quick_access_closed(self) -> None:
        if await asyncio.to_thread(self._svc().config.queue_qam_check):
            self._wake.set()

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

    async def list_backup_history(self, cursor: str | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().list_backup_history, cursor)

    async def compute_diff(
        self, remote_device_id: str, heroic: dict | None = None, revision: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().compute_diff, remote_device_id, heroic, revision)

    async def start_pull(
        self,
        remote_device_id: str,
        selections: list[dict[str, Any]],
        trigger_restart: bool = True,
        revision: str | None = None,
    ) -> dict[str, Any]:
        if self._pull_task and not self._pull_task.done():
            return {"ok": False, "error": "A sync operation is already running."}

        svc = self._svc()
        svc._pull_progress = {
            "status": "running",
            "operation": "restore" if revision else "import",
            "phase": "queued",
            "current": 0,
            "total": max(1, len(selections)),
            "percent": 0,
            "current_item": "",
            "message": "Preparing sync...",
            "error": "",
            "restart_scheduled": False,
        }
        self._pull_task = asyncio.create_task(self._run_pull(
            remote_device_id=remote_device_id,
            selections=selections,
            trigger_restart=trigger_restart,
            require_preview=True,
            revision=revision,
        ))
        return {"ok": True, "started": True}

    async def _run_pull(self, **options: Any) -> dict[str, Any]:
        result = await asyncio.to_thread(self._svc().apply_pull, **options)
        if not result["ok"] and decky is not None:
            # The wizard may be closed. Never put plugin paths into the notification.
            try:
                await decky.emit("import_failed", "restore" if options["revision"] else "import")
            except Exception:
                decky.logger.warning("Could not announce a failed import. Its status is still available.")
        return result

    async def dismiss_failure(self, outcome: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._svc().dismiss_failure, outcome)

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
