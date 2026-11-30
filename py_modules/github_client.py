from __future__ import annotations

import base64
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from .config import VAULT_SCHEMA_VERSION, build_ssl_context


class GitHubError(Exception):
    """Base error for GitHub REST / OAuth operations."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class GitHubAuthError(GitHubError):
    """Raised when GitHub authentication fails or is invalid."""


class PrivateRepoRequiredError(GitHubError):
    """Raised whenever a repository is not strictly private (`private: true`)."""


TransportFn = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]


def _default_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GitHubError(f"Network error contacting GitHub: {exc}") from exc


def compute_git_blob_sha1(data: bytes) -> str:
    """Compute the exact Git object SHA-1 for blob deduplication."""
    header = f"blob {len(data)}\0".encode("utf-8")
    return hashlib.sha1(header + data).hexdigest()


class GitHubClient:
    """Zero-CLI-dependency GitHub REST, OAuth Device Flow, and Git Trees client."""

    API_BASE = "https://api.github.com"
    OAUTH_BASE = "https://github.com"

    def __init__(
        self,
        transport: TransportFn | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._transport = transport or _default_transport
        self._timeout = timeout

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        token: str = "",
        json_body: Any = None,
        form_body: dict[str, str] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "DeckySync/1.0 (+https://github.com/MatthewJohnstonDev/decky-sync)",
        }
        if url.startswith(self.API_BASE):
            headers["Accept"] = "application/vnd.github+json"
            headers["X-GitHub-Api-Version"] = "2022-11-28"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if extra_headers:
            headers.update(extra_headers)

        raw_body: bytes | None = None
        if json_body is not None:
            raw_body = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        elif form_body is not None:
            raw_body = urllib.parse.urlencode(form_body).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"

        status, resp_bytes = self._transport(method, url, headers, raw_body, self._timeout)
        parsed: Any = {}
        if resp_bytes:
            try:
                parsed = json.loads(resp_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = {"raw": resp_bytes.decode("utf-8", errors="replace")}
        return status, parsed

    def _api(
        self,
        method: str,
        path: str,
        *,
        token: str,
        json_body: Any = None,
        expected: tuple[int, ...] = (200,),
    ) -> Any:
        url = f"{self.API_BASE}{path}"
        status, data = self._request_json(method, url, token=token, json_body=json_body)
        if status == 401:
            raise GitHubAuthError("GitHub token rejected or expired (401).", status_code=status, payload=data)
        if status not in expected:
            msg = data.get("message") if isinstance(data, dict) else str(data)
            raise GitHubError(f"GitHub API {method} {path} failed ({status}): {msg}", status_code=status, payload=data)
        return data

    # ------------------------------------------------------------------
    # OAuth Device Flow (QR login without typing tokens on Deck)
    # ------------------------------------------------------------------

    def start_device_flow(self, client_id: str, scope: str = "repo") -> dict[str, Any]:
        cid = client_id.strip()
        if not cid:
            raise GitHubAuthError("GitHub OAuth Client ID is required to start QR Device Flow.")
        status, data = self._request_json(
            "POST",
            f"{self.OAUTH_BASE}/login/device/code",
            form_body={"client_id": cid, "scope": scope},
        )
        if status != 200 or not isinstance(data, dict) or not data.get("device_code"):
            msg = data.get("error_description") or data.get("error") or f"HTTP {status}"
            raise GitHubAuthError(f"Failed to start GitHub Device Flow: {msg}", status_code=status, payload=data)
        return {
            "device_code": data["device_code"],
            "user_code": data["user_code"],
            "verification_uri": data.get("verification_uri", "https://github.com/login/device"),
            "expires_in": int(data.get("expires_in", 900)),
            "interval": int(data.get("interval", 5)),
        }

    def poll_device_flow(self, client_id: str, device_code: str) -> dict[str, Any]:
        cid = client_id.strip()
        if not cid or not device_code:
            raise GitHubAuthError("Missing client_id or device_code for Device Flow poll.")
        status, data = self._request_json(
            "POST",
            f"{self.OAUTH_BASE}/login/oauth/access_token",
            form_body={
                "client_id": cid,
                "device_code": device_code,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            },
        )
        if status != 200 or not isinstance(data, dict):
            raise GitHubAuthError(f"Device Flow poll failed ({status}).", status_code=status, payload=data)
        if data.get("access_token"):
            user = self.get_authenticated_user(data["access_token"])
            return {
                "status": "authorized",
                "access_token": data["access_token"],
                "token_type": data.get("token_type", "bearer"),
                "username": user["login"],
                "avatar_url": user.get("avatar_url", ""),
            }
        err = str(data.get("error", "authorization_pending"))
        if err == "authorization_pending":
            return {"status": "pending", "interval": int(data.get("interval", 5))}
        if err == "slow_down":
            return {"status": "slow_down", "interval": int(data.get("interval", 10))}
        if err == "expired_token":
            return {"status": "expired", "message": "Device code expired. Start sign-in again."}
        if err == "access_denied":
            return {"status": "denied", "message": "GitHub authorization was denied."}
        return {
            "status": "error",
            "message": data.get("error_description") or err,
        }

    # ------------------------------------------------------------------
    # User & Private Repository Guardrails
    # ------------------------------------------------------------------

    def get_authenticated_user(self, token: str) -> dict[str, Any]:
        data = self._api("GET", "/user", token=token, expected=(200,))
        if not isinstance(data, dict) or not data.get("login"):
            raise GitHubAuthError("Failed to read authenticated GitHub user profile.")
        return {
            "login": str(data["login"]),
            "name": str(data.get("name") or data["login"]),
            "avatar_url": str(data.get("avatar_url") or ""),
        }

    def list_private_repos(self, token: str) -> list[dict[str, Any]]:
        data = self._api(
            "GET",
            "/user/repos?visibility=private&affiliation=owner,collaborator&per_page=100&sort=updated",
            token=token,
            expected=(200,),
        )
        if not isinstance(data, list):
            return []
        repos: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            if item.get("private") is not True:
                continue
            owner_obj = item.get("owner") or {}
            repos.append(
                {
                    "owner": str(owner_obj.get("login", "")),
                    "name": str(item.get("name", "")),
                    "full_name": str(item.get("full_name", "")),
                    "default_branch": str(item.get("default_branch") or "main"),
                    "private": True,
                    "html_url": str(item.get("html_url", "")),
                }
            )
        return repos

    def get_repo(self, token: str, owner: str, repo: str) -> dict[str, Any]:
        return self._api("GET", f"/repos/{owner}/{repo}", token=token, expected=(200,))

    def assert_private_repo(self, token: str, owner: str, repo: str) -> dict[str, Any]:
        """Strictly verify repo['private'] is True before allowing any vault read/push."""
        info = self.get_repo(token, owner, repo)
        if info.get("private") is not True:
            raise PrivateRepoRequiredError(
                f"Repository {owner}/{repo} is PUBLIC. Decky Sync requires a private repository "
                "because $DECKY_HOME/settings/ often contains plaintext API keys and user tokens."
            )
        return info

    def create_or_link_private_repo(
        self,
        token: str,
        *,
        repo_name: str,
        owner: str = "",
        create_if_missing: bool = True,
    ) -> dict[str, Any]:
        user = self.get_authenticated_user(token)
        target_owner = (owner or user["login"]).strip()
        target_repo = repo_name.strip()
        if not target_repo:
            raise GitHubError("Repository name cannot be empty.")

        url = f"{self.API_BASE}/repos/{target_owner}/{target_repo}"
        status, existing = self._request_json("GET", url, token=token)
        if status == 200 and isinstance(existing, dict):
            if existing.get("private") is not True:
                raise PrivateRepoRequiredError(
                    f"Repository {target_owner}/{target_repo} already exists as a PUBLIC repository. "
                    "Choose a new name or mark the repository private on GitHub first."
                )
            return {
                "owner": target_owner,
                "name": str(existing["name"]),
                "default_branch": str(existing.get("default_branch") or "main"),
                "private": True,
                "created": False,
                "html_url": str(existing.get("html_url", "")),
            }

        if status != 404:
            msg = existing.get("message") if isinstance(existing, dict) else str(existing)
            raise GitHubError(f"Unable to check repository {target_owner}/{target_repo} ({status}): {msg}", status)

        if not create_if_missing:
            raise GitHubError(f"Repository {target_owner}/{target_repo} was not found.", status_code=404)

        if target_owner.lower() != user["login"].lower():
            raise GitHubError(
                f"Automatic creation only supports your own account ({user['login']}). "
                "Create the private repository in GitHub first, then select it here."
            )

        created = self._api(
            "POST",
            "/user/repos",
            token=token,
            json_body={
                "name": target_repo,
                "description": "Private Decky Loader configuration vault managed by Decky Sync",
                "private": True,
                "auto_init": True,
            },
            expected=(201,),
        )
        if created.get("private") is not True:
            raise PrivateRepoRequiredError("Created repository did not report private=True; aborting.")
        return {
            "owner": target_owner,
            "name": str(created["name"]),
            "default_branch": str(created.get("default_branch") or "main"),
            "private": True,
            "created": True,
            "html_url": str(created.get("html_url", "")),
        }

    # ------------------------------------------------------------------
    # Git Data API (Trees, Blobs, Atomic Commits)
    # ------------------------------------------------------------------

    def get_branch_head(
        self, token: str, owner: str, repo: str, branch: str
    ) -> tuple[str | None, str | None]:
        """Return (head_commit_sha, root_tree_sha) or (None, None) on an empty repository."""
        status, ref_data = self._request_json(
            "GET",
            f"{self.API_BASE}/repos/{owner}/{repo}/git/ref/heads/{urllib.parse.quote(branch, safe='')}",
            token=token,
        )
        if status in (404, 409):
            return None, None
        if status == 401:
            raise GitHubAuthError("GitHub token rejected (401).", status_code=status, payload=ref_data)
        if status != 200 or not isinstance(ref_data, dict):
            msg = ref_data.get("message") if isinstance(ref_data, dict) else str(ref_data)
            raise GitHubError(f"Failed to read branch heads/{branch} ({status}): {msg}", status_code=status)

        commit_sha = str((ref_data.get("object") or {}).get("sha", ""))
        commit_obj = self._api("GET", f"/repos/{owner}/{repo}/git/commits/{commit_sha}", token=token, expected=(200,))
        tree_sha = str((commit_obj.get("tree") or {}).get("sha", ""))
        return commit_sha, tree_sha

    def get_recursive_tree(
        self, token: str, owner: str, repo: str, tree_sha: str
    ) -> list[dict[str, Any]]:
        data = self._api(
            "GET",
            f"/repos/{owner}/{repo}/git/trees/{tree_sha}?recursive=1",
            token=token,
            expected=(200,),
        )
        tree = data.get("tree") if isinstance(data, dict) else []
        return tree if isinstance(tree, list) else []

    def get_blob_bytes(self, token: str, owner: str, repo: str, blob_sha: str) -> bytes:
        data = self._api(
            "GET",
            f"/repos/{owner}/{repo}/git/blobs/{blob_sha}",
            token=token,
            expected=(200,),
        )
        content = str(data.get("content", "")).replace("\n", "")
        encoding = str(data.get("encoding", "base64"))
        if encoding == "base64":
            return base64.b64decode(content)
        return content.encode("utf-8")

    def create_blob(self, token: str, owner: str, repo: str, content_bytes: bytes) -> str:
        encoded = base64.b64encode(content_bytes).decode("ascii")
        data = self._api(
            "POST",
            f"/repos/{owner}/{repo}/git/blobs",
            token=token,
            json_body={"content": encoded, "encoding": "base64"},
            expected=(201,),
        )
        return str(data["sha"])

    def _ensure_initialized_head(
        self,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        vault_file: bytes | None = None,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        head_commit_sha, root_tree_sha = self.get_branch_head(token, owner, repo, branch)
        if head_commit_sha is None or root_tree_sha is None:
            seed_bytes = vault_file or (
                json.dumps({"schema_version": VAULT_SCHEMA_VERSION}, indent=2) + "\n"
            ).encode("utf-8")
            self._api(
                "PUT",
                f"/repos/{owner}/{repo}/contents/vault.json",
                token=token,
                json_body={
                    "message": "Initialize Decky Sync vault",
                    "content": base64.b64encode(seed_bytes).decode("ascii"),
                    "branch": branch,
                },
                expected=(200, 201),
            )
            head_commit_sha, root_tree_sha = self.get_branch_head(token, owner, repo, branch)

        existing_tree = (
            self.get_recursive_tree(token, owner, repo, root_tree_sha)
            if root_tree_sha
            else []
        )
        return head_commit_sha, existing_tree

    def _commit_tree_updates(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        head_commit_sha: str | None,
        existing_blobs: dict[str, dict[str, str]],
        preserved_entries: list[dict[str, str]],
        desired_files: dict[str, bytes],
        commit_message: str,
    ) -> dict[str, Any]:
        new_tree_entries = list(preserved_entries)
        uploaded_blobs = 0
        reused_blobs = 0

        for rel_path, content in sorted(desired_files.items()):
            local_git_sha = compute_git_blob_sha1(content)
            prev = existing_blobs.get(rel_path)
            if prev and prev["sha"] == local_git_sha:
                blob_sha = prev["sha"]
                reused_blobs += 1
            else:
                blob_sha = self.create_blob(token, owner, repo, content)
                uploaded_blobs += 1
            new_tree_entries.append(
                {
                    "path": rel_path,
                    "mode": "100644",
                    "type": "blob",
                    "sha": blob_sha,
                }
            )

        created_tree = self._api(
            "POST",
            f"/repos/{owner}/{repo}/git/trees",
            token=token,
            json_body={"tree": new_tree_entries},
            expected=(201,),
        )
        new_tree_sha = str(created_tree["sha"])

        commit_body: dict[str, Any] = {
            "message": commit_message,
            "tree": new_tree_sha,
        }
        if head_commit_sha:
            commit_body["parents"] = [head_commit_sha]

        created_commit = self._api(
            "POST",
            f"/repos/{owner}/{repo}/git/commits",
            token=token,
            json_body=commit_body,
            expected=(201,),
        )
        new_commit_sha = str(created_commit["sha"])

        self._api(
            "PATCH",
            f"/repos/{owner}/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe='')}",
            token=token,
            json_body={"sha": new_commit_sha, "force": False},
            expected=(200,),
        )

        return {
            "commit_sha": new_commit_sha,
            "tree_sha": new_tree_sha,
            "uploaded_blobs": uploaded_blobs,
            "reused_blobs": reused_blobs,
        }

    def push_device_snapshot(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        device_id: str,
        snapshot_files: dict[str, bytes],
        vault_file: bytes | None = None,
        commit_message: str = "",
    ) -> dict[str, Any]:
        """Atomically replace devices/<device_id>/ in a single Git commit."""
        self.assert_private_repo(token, owner, repo)
        head_commit_sha, existing_tree = self._ensure_initialized_head(
            token, owner, repo, branch, vault_file
        )

        device_prefix = f"devices/{device_id}/"
        existing_blobs: dict[str, dict[str, str]] = {}
        preserved_entries: list[dict[str, str]] = []

        for item in existing_tree:
            if item.get("type") != "blob":
                continue
            path = str(item.get("path", ""))
            existing_blobs[path] = {
                "sha": str(item.get("sha", "")),
                "mode": str(item.get("mode") or "100644"),
            }
            if path.startswith(device_prefix) or path == "vault.json":
                continue
            preserved_entries.append(
                {
                    "path": path,
                    "mode": str(item.get("mode") or "100644"),
                    "type": "blob",
                    "sha": str(item.get("sha", "")),
                }
            )

        desired_files = dict(snapshot_files)
        if vault_file is not None:
            desired_files["vault.json"] = vault_file
        elif "vault.json" in existing_blobs:
            preserved_entries.append(
                {
                    "path": "vault.json",
                    "mode": existing_blobs["vault.json"]["mode"],
                    "type": "blob",
                    "sha": existing_blobs["vault.json"]["sha"],
                }
            )

        res = self._commit_tree_updates(
            token=token,
            owner=owner,
            repo=repo,
            branch=branch,
            head_commit_sha=head_commit_sha,
            existing_blobs=existing_blobs,
            preserved_entries=preserved_entries,
            desired_files=desired_files,
            commit_message=commit_message or f"Sync snapshot from {device_id}",
        )
        res["total_device_files"] = len(snapshot_files)
        return res

    # ------------------------------------------------------------------
    # Shared Master Baseline & Publish Log
    # ------------------------------------------------------------------

    def get_master_manifest(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
    ) -> dict[str, Any] | None:
        self.assert_private_repo(token, owner, repo)
        _, root_tree_sha = self.get_branch_head(token, owner, repo, branch)
        if not root_tree_sha:
            return None
        tree = self.get_recursive_tree(token, owner, repo, root_tree_sha)
        for item in tree:
            if item.get("type") == "blob" and item.get("path") == "master/master.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                try:
                    data = json.loads(raw.decode("utf-8"))
                    return data if isinstance(data, dict) else None
                except (UnicodeDecodeError, json.JSONDecodeError):
                    return None
        return None

    def publish_to_master(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        device_id: str,
        display_name: str,
        master_plugin_files: dict[str, bytes],
        published_folders: list[str],
        remove_from_master: list[str] | None = None,
        mode: str = "merge",
        expected_master_rev: int | None = None,
        allow_behind: bool = False,
        device_snapshot_files: dict[str, bytes] | None = None,
        vault_file: bytes | None = None,
        summary: str = "",
        published_at: str = "",
    ) -> dict[str, Any]:
        """Atomically update master/ (plus optional devices/<id>/) with out-of-date check."""
        self.assert_private_repo(token, owner, repo)
        head_commit_sha, existing_tree = self._ensure_initialized_head(
            token, owner, repo, branch, vault_file
        )

        existing_master: dict[str, Any] | None = None
        existing_blobs: dict[str, dict[str, str]] = {}
        for item in existing_tree:
            if item.get("type") != "blob":
                continue
            path = str(item.get("path", ""))
            existing_blobs[path] = {
                "sha": str(item.get("sha", "")),
                "mode": str(item.get("mode") or "100644"),
            }
            if path == "master/master.json":
                try:
                    raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                    parsed = json.loads(raw.decode("utf-8"))
                    if isinstance(parsed, dict):
                        existing_master = parsed
                except (UnicodeDecodeError, json.JSONDecodeError):
                    existing_master = None

        current_rev = int((existing_master or {}).get("revision") or 0)
        if (
            expected_master_rev is not None
            and current_rev > expected_master_rev
            and not allow_behind
        ):
            return {
                "ok": False,
                "behind": True,
                "master": existing_master,
                "revision": current_rev,
            }

        removed_set = set(remove_from_master or ())
        published_set = set(published_folders)
        device_prefix = f"devices/{device_id}/"
        preserved_entries: list[dict[str, str]] = []

        for path, blob_info in existing_blobs.items():
            if path in ("vault.json", "master/master.json"):
                continue
            if device_snapshot_files is not None and path.startswith(device_prefix):
                continue
            if path.startswith("master/plugins/"):
                if mode == "replace":
                    continue
                inner = path[len("master/plugins/"):]
                folder = inner.split("/", 1)[0]
                if folder in published_set or folder in removed_set:
                    continue
            preserved_entries.append(
                {
                    "path": path,
                    "mode": blob_info["mode"],
                    "type": "blob",
                    "sha": blob_info["sha"],
                }
            )

        desired_files = dict(master_plugin_files)
        if device_snapshot_files:
            desired_files.update(device_snapshot_files)
        if vault_file is not None:
            desired_files["vault.json"] = vault_file
        elif "vault.json" in existing_blobs:
            preserved_entries.append(
                {
                    "path": "vault.json",
                    "mode": existing_blobs["vault.json"]["mode"],
                    "type": "blob",
                    "sha": existing_blobs["vault.json"]["sha"],
                }
            )

        # Count distinct plugins remaining in master/plugins/ after merge/replace
        master_folders = set(published_set) - removed_set
        for entry in preserved_entries:
            p = entry["path"]
            if p.startswith("master/plugins/"):
                master_folders.add(p[len("master/plugins/"):].split("/", 1)[0])

        next_rev = current_rev + 1
        timestamp = published_at or ""
        if not timestamp:
            from datetime import datetime, timezone

            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        prev_log = existing_master.get("publish_log") if isinstance(existing_master, dict) else []
        if not isinstance(prev_log, list):
            prev_log = []

        new_entry = {
            "revision": next_rev,
            "device_id": device_id,
            "display_name": display_name,
            "published_at": timestamp,
            "mode": mode,
            "published_count": len(published_set),
            "removed_count": len(removed_set),
            "summary": summary
            or f"Published {len(published_set)} plugin(s) to Master ({mode})",
        }
        next_master = {
            "schema_version": VAULT_SCHEMA_VERSION,
            "revision": next_rev,
            "updated_at": timestamp,
            "last_published_by_id": device_id,
            "last_published_by_name": display_name,
            "plugin_count": len(master_folders),
            "publish_log": [new_entry, *prev_log[:29]],
        }
        desired_files["master/master.json"] = (
            json.dumps(next_master, indent=2, sort_keys=False) + "\n"
        ).encode("utf-8")

        commit_res = self._commit_tree_updates(
            token=token,
            owner=owner,
            repo=repo,
            branch=branch,
            head_commit_sha=head_commit_sha,
            existing_blobs=existing_blobs,
            preserved_entries=preserved_entries,
            desired_files=desired_files,
            commit_message=f"Publish Master Rev {next_rev} from {display_name} ({device_id})",
        )
        return {
            "ok": True,
            "behind": False,
            "master": next_master,
            "revision": next_rev,
            **commit_res,
        }

    # ------------------------------------------------------------------
    # Remote Device & Master Discovery / Snapshot Reading
    # ------------------------------------------------------------------

    def _parse_plugins_tree(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        tree: list[dict[str, Any]],
        plugins_prefix: str,
    ) -> list[dict[str, Any]]:
        plugins_map: dict[str, dict[str, Any]] = {}
        for item in tree:
            if item.get("type") != "blob":
                continue
            path = str(item.get("path", ""))
            if not path.startswith(plugins_prefix):
                continue
            plugin_rel = path[len(plugins_prefix):]
            parts = plugin_rel.split("/", 1)
            if len(parts) < 2:
                continue
            folder_name, inner_path = parts[0], parts[1]
            p_entry = plugins_map.setdefault(
                folder_name,
                {
                    "folder_name": folder_name,
                    "meta": {},
                    "plugin_zip_blob_sha": "",
                    "plugin_zip_size": 0,
                    "settings_files": {},
                    "settings_hashes": {},
                },
            )
            if inner_path == "meta.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                p_entry["meta"] = json.loads(raw.decode("utf-8"))
            elif inner_path == "plugin.zip":
                p_entry["plugin_zip_blob_sha"] = str(item["sha"])
                p_entry["plugin_zip_size"] = int(item.get("size") or 0)
            elif inner_path.startswith("settings/"):
                settings_rel = inner_path[len("settings/"):]
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                p_entry["settings_files"][settings_rel] = raw
                p_entry["settings_hashes"][settings_rel] = hashlib.sha256(raw).hexdigest()

        plugins_list: list[dict[str, Any]] = []
        for folder_name in sorted(plugins_map.keys(), key=str.lower):
            entry = plugins_map[folder_name]
            meta = entry.get("meta") or {}
            merged_hashes = dict(entry["settings_hashes"])
            if not merged_hashes and isinstance(meta.get("settings_hashes"), dict):
                merged_hashes = {
                    str(k): str(v) for k, v in meta["settings_hashes"].items()
                }
            plugins_list.append(
                {
                    "folder_name": folder_name,
                    "package_name": str(meta.get("package_name") or folder_name.lower()),
                    "display_name": str(meta.get("display_name") or folder_name),
                    "version": str(meta.get("version") or "0.0.0"),
                    "author": str(meta.get("author") or "Unknown"),
                    "source_type": str(meta.get("source_type") or "sideloaded"),
                    "store_channel": str(meta.get("store_channel") or "stable"),
                    "upstream_repo": str(meta.get("upstream_repo") or ""),
                    "download_url": str(meta.get("download_url") or ""),
                    "sha256": str(meta.get("sha256") or ""),
                    "requires_root": bool(meta.get("requires_root", False)),
                    "hardware_sensitive": bool(meta.get("hardware_sensitive", False)),
                    "settings_folder": str(meta.get("settings_folder") or folder_name),
                    "has_settings": bool(entry["settings_files"]) or bool(meta.get("has_settings", False)),
                    "settings_hashes": merged_hashes,
                    "settings_complete": (
                        meta.get("settings_complete") is True
                        and entry["settings_hashes"] == meta.get("settings_hashes")
                    ),
                    "settings_files": entry["settings_files"],
                    "plugin_zip_blob_sha": entry["plugin_zip_blob_sha"],
                    "plugin_zip_size": entry["plugin_zip_size"],
                }
            )
        return plugins_list

    def fetch_master_snapshot(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
    ) -> dict[str, Any]:
        self.assert_private_repo(token, owner, repo)
        _, root_tree_sha = self.get_branch_head(token, owner, repo, branch)
        if not root_tree_sha:
            raise GitHubError("Vault has no commits yet.")

        tree = self.get_recursive_tree(token, owner, repo, root_tree_sha)
        master_manifest: dict[str, Any] | None = None
        for item in tree:
            if item.get("type") == "blob" and item.get("path") == "master/master.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                master_manifest = json.loads(raw.decode("utf-8"))
                break

        if not master_manifest:
            raise GitHubError(
                "No Shared Master baseline exists in this vault yet. Publish from a device first."
            )

        # Look up the publisher's device hardware info if available so hardware mismatch checks still apply
        publisher_id = str(master_manifest.get("last_published_by_id") or "")
        publisher_hw = "Unknown"
        if publisher_id:
            dev_path = f"devices/{publisher_id}/device.json"
            for item in tree:
                if item.get("type") == "blob" and item.get("path") == dev_path:
                    try:
                        dev_raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                        publisher_hw = str(json.loads(dev_raw.decode("utf-8")).get("hardware_product") or "Unknown")
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        pass
                    break

        plugins_list = self._parse_plugins_tree(
            token=token,
            owner=owner,
            repo=repo,
            tree=tree,
            plugins_prefix="master/plugins/",
        )
        rev = int(master_manifest.get("revision") or 0)
        synthetic_device = {
            "device_id": "__master__",
            "display_name": f"Shared Master (Rev {rev})",
            "hardware_product": publisher_hw,
            "last_pushed_at": str(master_manifest.get("updated_at") or ""),
            "plugin_count": len(plugins_list),
            "last_published_by_name": str(master_manifest.get("last_published_by_name") or ""),
            "revision": rev,
        }
        return {
            "master": master_manifest,
            "device": synthetic_device,
            "plugins": plugins_list,
        }

    def list_remote_devices(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
    ) -> list[dict[str, Any]]:
        self.assert_private_repo(token, owner, repo)
        _, root_tree_sha = self.get_branch_head(token, owner, repo, branch)
        if not root_tree_sha:
            return []
        tree = self.get_recursive_tree(token, owner, repo, root_tree_sha)
        devices: list[dict[str, Any]] = []
        for item in tree:
            if item.get("type") != "blob":
                continue
            path = str(item.get("path", ""))
            parts = path.split("/")
            if len(parts) == 3 and parts[0] == "devices" and parts[2] == "device.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                try:
                    manifest = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if isinstance(manifest, dict):
                    manifest.setdefault("device_id", parts[1])
                    devices.append(manifest)
        devices.sort(key=lambda d: str(d.get("last_pushed_at", "")), reverse=True)
        return devices

    def fetch_remote_device_snapshot(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        remote_device_id: str,
    ) -> dict[str, Any]:
        self.assert_private_repo(token, owner, repo)
        _, root_tree_sha = self.get_branch_head(token, owner, repo, branch)
        if not root_tree_sha:
            raise GitHubError(f"Repository {owner}/{repo} has no commits yet.")

        tree = self.get_recursive_tree(token, owner, repo, root_tree_sha)
        prefix = f"devices/{remote_device_id}/"
        device_manifest: dict[str, Any] = {"device_id": remote_device_id}

        for item in tree:
            if item.get("type") == "blob" and item.get("path") == f"{prefix}device.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                device_manifest = json.loads(raw.decode("utf-8"))
                break

        plugins_list = self._parse_plugins_tree(
            token=token,
            owner=owner,
            repo=repo,
            tree=tree,
            plugins_prefix=f"{prefix}plugins/",
        )
        return {
            "device": device_manifest,
            "plugins": plugins_list,
        }
