from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from . import portable
from .schedule import BackupDeferred
from .config import USER_AGENT, VAULT_SCHEMA_VERSION, build_ssl_context


class GitHubError(Exception):
    """Base error for GitHub REST / OAuth operations."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class _NotFastForward(GitHubError):
    """GitHub rejected publication because the commit no longer extends the branch."""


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


def device_digest(blobs: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(blobs, sort_keys=True).encode()).hexdigest()


def compute_git_blob_sha1(data: bytes) -> str:
    """Compute the exact Git object SHA-1 for blob deduplication."""
    header = f"blob {len(data)}\0".encode("utf-8")
    digest = hashlib.sha1(header)
    digest.update(data)
    return digest.hexdigest()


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
            "User-Agent": USER_AGENT,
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
            extra_headers={"Cache-Control": "no-cache"},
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
        if not isinstance(data, dict) or not isinstance(data.get("tree"), list) or data.get("truncated"):
            raise GitHubError("GitHub returned an incomplete vault file list. Sync stopped to protect other backups.")
        return data["tree"]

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
    ) -> tuple[str, str, list[dict[str, Any]]]:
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

        if not head_commit_sha or not root_tree_sha:
            raise GitHubError("Could not determine the vault's current revision.")
        return head_commit_sha, root_tree_sha, self.get_recursive_tree(token, owner, repo, root_tree_sha)

    def _commit_tree_updates(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        head_commit_sha: str,
        base_tree: str,
        existing_blobs: dict[str, str],
        desired_files: dict[str, bytes],
        commit_message: str,
        uploaded: dict[str, str] | None = None,
        device_hashes: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        # The caller retains these immutable blobs across retries of the same snapshot.
        if uploaded is None:
            uploaded = {}
        new_tree_entries = [
            {"path": path, "mode": "100644", "type": "blob", "sha": None}
            for path in sorted(existing_blobs.keys() - desired_files.keys())
        ]
        for rel_path, content in sorted(desired_files.items()):
            local_git_sha = (device_hashes or {}).get(rel_path) or compute_git_blob_sha1(content)
            prev = existing_blobs.get(rel_path)
            if prev == local_git_sha:
                continue
            if rel_path not in uploaded:
                uploaded[rel_path] = self.create_blob(token, owner, repo, content)
            new_tree_entries.append(
                {
                    "path": rel_path,
                    "mode": "100644",
                    "type": "blob",
                    "sha": uploaded[rel_path],
                }
            )

        if not new_tree_entries:
            return {
                "commit_sha": head_commit_sha,
                "tree_sha": base_tree,
                "uploaded_blobs": len(uploaded),
                "reused_blobs": len(desired_files) - len(uploaded),
            }

        created_tree = self._api(
            "POST",
            f"/repos/{owner}/{repo}/git/trees",
            token=token,
            json_body={"base_tree": base_tree, "tree": new_tree_entries},
            expected=(201,),
        )
        new_tree_sha = str(created_tree["sha"])

        created_commit = self._api(
            "POST",
            f"/repos/{owner}/{repo}/git/commits",
            token=token,
            json_body={"message": commit_message, "tree": new_tree_sha, "parents": [head_commit_sha]},
            expected=(201,),
        )
        new_commit_sha = str(created_commit["sha"])

        try:
            self._api(
                "PATCH",
                f"/repos/{owner}/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe='')}",
                token=token,
                json_body={"sha": new_commit_sha, "force": False},
                expected=(200,),
            )
        except GitHubError as exc:
            message = str(exc.payload.get("message", "")) if isinstance(exc.payload, dict) else ""
            if exc.status_code in (409, 422) and "fast forward" in message.lower().replace("-", " "):
                raise _NotFastForward("The vault changed during backup. Please try again.") from exc
            raise

        return {
            "commit_sha": new_commit_sha,
            "tree_sha": new_tree_sha,
            "uploaded_blobs": len(uploaded),
            "reused_blobs": len(desired_files) - len(uploaded),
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
        previous_backup: str | None = None,
        previous_digest: str = "",
        changes_only: bool = False,
        check_local_first: bool = False,
        excluded_folders: list[str] | None = None,
    ) -> dict[str, Any]:
        """Atomically replace devices/<device_id>/ in a single Git commit."""
        device_prefix = f"devices/{device_id}/"
        if any(not path.startswith(device_prefix) for path in snapshot_files):
            raise GitHubError("Snapshot contains files outside this device's folder.")

        path = device_prefix + "device.json"
        hashes = {key: compute_git_blob_sha1(data) for key, data in snapshot_files.items()}
        if check_local_first and changes_only and previous_digest and previous_backup:
            # Avoid GitHub requests on routine QAM closes. Compare with the exact bytes of
            # the last upload, substituting its timestamp into the freshly built manifest.
            manifest = json.loads(snapshot_files[path])
            manifest["last_pushed_at"] = previous_backup
            prior = (json.dumps(manifest, indent=2) + "\n").encode()
            if device_digest({**hashes, path: compute_git_blob_sha1(prior)}) == previous_digest:
                return {"unchanged": True, "device_digest": previous_digest}

        self.assert_private_repo(token, owner, repo)
        head_commit_sha, base_tree, existing_tree = self._ensure_initialized_head(
            token, owner, repo, branch, vault_file
        )

        def device_blobs(tree: list[dict[str, Any]]) -> dict[str, str]:
            # Only this device's files may be pruned. Inherit other folders from base_tree.
            return {
                item["path"]: item["sha"] for item in tree
                if item.get("type") == "blob" and item["path"].startswith(device_prefix)
            }

        def marker(tree: list[dict[str, Any]]) -> str | None:
            return next((i["sha"] for i in tree if i["path"] == "vault.json"), None)

        original = device_blobs(existing_tree)
        if previous_backup is not None and original:
            # A background retry must not overwrite another device using the same folder.
            if (not previous_backup or path not in original
                    or (previous_digest and device_digest(original) != previous_digest)):
                raise BackupDeferred("Check this device folder and make a manual backup first.", review=True)
            # Leaving out a plugin the user excluded is deliberate. Anything else needs review.
            excluded = tuple(f"{device_prefix}plugins/{name}/" for name in excluded_folders or ())
            expected = {key: sha for key, sha in original.items() if not key.startswith(excluded)}
            missing = expected.keys() - snapshot_files.keys()
            removed = sorted(key.split("/")[3] for key in missing
                             if key.endswith("/meta.json") and key.count("/") == 4)
            if removed:
                raise BackupDeferred("A plugin is missing. Confirm removals with a manual backup.",
                                     review=True, missing=removed)

            def settings_owners(files: dict[str, str]) -> set[str]:
                return {key.split("/settings/", 1)[0] for key in files if "/settings/" in key}

            missing_settings = settings_owners(expected) - settings_owners(hashes)
            if missing_settings:
                raise BackupDeferred("A plugin’s settings are missing. Review them and back up manually.",
                                     review=True,
                                     missing=sorted(key.rsplit("/", 1)[-1] for key in missing_settings))
            old = json.loads(self.get_blob_bytes(token, owner, repo, original[path]))
            if not isinstance(old, dict) or old.pop("last_pushed_at", None) != previous_backup:
                raise BackupDeferred("Device folder changed elsewhere. Check the folder ID before backing up manually.",
                                     review=True)
            current = json.loads(snapshot_files[path])
            current.pop("last_pushed_at")
            if changes_only and old == current and original == {**hashes, path: original[path]}:
                return {"unchanged": True, "device_digest": device_digest(original)}
        original_marker = current_marker = marker(existing_tree)
        desired_files = dict(snapshot_files)
        if vault_file is not None:
            desired_files["vault.json"] = vault_file

        uploaded: dict[str, str] = {}
        existing_blobs = original.copy()
        for attempt in range(3):
            if vault_file is not None and current_marker:
                existing_blobs["vault.json"] = current_marker
            try:
                res = self._commit_tree_updates(
                    token=token,
                    owner=owner,
                    repo=repo,
                    branch=branch,
                    head_commit_sha=head_commit_sha,
                    existing_blobs=existing_blobs,
                    base_tree=base_tree,
                    desired_files=desired_files,
                    commit_message=commit_message or f"Sync snapshot from {device_id}",
                    uploaded=uploaded,
                    device_hashes=hashes,
                )
                break
            except _NotFastForward:
                if attempt == 2:
                    raise
                # Refresh the parent AND tree. Never create a deleted branch on retry.
                self.assert_private_repo(token, owner, repo)
                head_commit_sha, base_tree = self.get_branch_head(token, owner, repo, branch)
                if not head_commit_sha or not base_tree:
                    raise GitHubError("The vault branch disappeared during backup. Check your vault settings.")
                existing_tree = self.get_recursive_tree(token, owner, repo, base_tree)
                existing_blobs = device_blobs(existing_tree)
                if existing_blobs != original and existing_blobs != hashes:
                    raise GitHubError(
                        "Another backup changed this device's folder. Its changes were kept. "
                        "Check that each device has a different Device Folder ID before trying again."
                    )
                current_marker = marker(existing_tree)
                if vault_file is not None and current_marker not in (original_marker, compute_git_blob_sha1(vault_file)):
                    raise GitHubError("The vault metadata changed during backup. Please try again.")
        res["device_digest"] = device_digest(hashes)
        res["total_device_files"] = len(snapshot_files)
        return res

    # ------------------------------------------------------------------
    # Remote Device Discovery / Snapshot Reading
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
                    "settings_blobs": {},
                    "portable": {},
                },
            )
            if inner_path == "meta.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                p_entry["meta"] = self._read_manifest(raw, path)
            elif inner_path == "plugin.zip":
                p_entry["plugin_zip_blob_sha"] = str(item["sha"])
                p_entry["plugin_zip_size"] = int(item.get("size") or 0)
            elif inner_path in ("portable/matches.json", "portable/collections.json"):
                kind = inner_path.removeprefix("portable/").removesuffix(".json")
                p_entry["portable"][kind] = item
            elif inner_path.startswith("settings/"):
                settings_rel = inner_path[len("settings/"):]
                p_entry["settings_blobs"][settings_rel] = str(item["sha"])

        plugins_list: list[dict[str, Any]] = []
        for folder_name in sorted(plugins_map.keys(), key=str.lower):
            entry = plugins_map[folder_name]
            meta = entry.get("meta") or {}
            is_heroic = portable.heroic(folder_name, meta.get("package_name"), meta.get("display_name"))
            if is_heroic or portable.protected_settings(str(meta.get("settings_folder") or folder_name)):
                entry["settings_blobs"] = {}  # Also block legacy backups before fetching any raw settings.
            documents = {}
            if is_heroic and (entry["portable"] or "portable_hashes" in meta):
                checksums = meta.get("portable_hashes")
                for kind in portable.KINDS:
                    item = entry["portable"].get(kind)
                    if not item or not isinstance(checksums, dict) or int(item.get("size") or 0) > portable.MAX_BYTES:
                        raise GitHubError("Incomplete or oversized Heroic backup.")
                    data = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                    if len(data) > portable.MAX_BYTES or hashlib.sha256(data).hexdigest() != checksums.get(kind):
                        raise GitHubError("Heroic backup checksum mismatch.")
                    try:
                        documents[kind] = portable.select(kind, json.loads(data))
                    except (ValueError, RecursionError) as exc:
                        raise GitHubError("Invalid or unsupported Heroic backup.") from exc
            # Preview using the manifest. Keep immutable blob IDs, not the settings contents.
            declared = meta.get("settings_hashes")
            hashes = {}
            for rel, sha in entry["settings_blobs"].items():
                digest = declared.get(rel) if isinstance(declared, dict) else None
                if not digest:  # Legacy vaults may not include hashes.
                    digest = hashlib.sha256(self.get_blob_bytes(token, owner, repo, sha)).hexdigest()
                hashes[rel] = digest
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
                    "heroic": is_heroic,
                    "portable": documents,
                    "has_settings": bool(hashes),
                    "settings_hashes": hashes,
                    "settings_complete": (
                        meta.get("settings_complete") is True
                        and hashes == declared
                    ),
                    "settings_blobs": entry["settings_blobs"],
                    "plugin_zip_blob_sha": entry["plugin_zip_blob_sha"],
                    "plugin_zip_size": entry["plugin_zip_size"],
                }
            )
        return plugins_list

    @staticmethod
    def _read_manifest(raw: bytes, path: str) -> dict[str, Any]:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubError(f"Invalid snapshot metadata in {path}.") from exc
        if not isinstance(data, dict):
            raise GitHubError(f"Invalid snapshot metadata in {path}.")
        return data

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
                    manifest["device_id"] = parts[1]
                    devices.append(manifest)
        devices.sort(key=lambda d: str(d.get("last_pushed_at", "")), reverse=True)
        return devices

    def list_device_versions(
        self, *, token: str, owner: str, repo: str, ref: str, device_id: str, limit: int,
    ) -> list[dict[str, str]]:
        self.assert_private_repo(token, owner, repo)
        query = urllib.parse.urlencode({
            "sha": ref, "path": f"devices/{device_id}", "per_page": limit,
        })
        try:
            rows = self._api("GET", f"/repos/{owner}/{repo}/commits?{query}", token=token)
        except GitHubError as exc:
            if exc.status_code == 409:  # GitHub returns a conflict for an empty repository.
                return []
            raise
        if not isinstance(rows, list):
            raise GitHubError("Invalid backup history from GitHub.")
        versions = []
        for row in rows:
            try:
                revision = row["sha"]
                tree = row["commit"]["tree"]["sha"]
                date = row["commit"]["committer"]["date"]
            except (KeyError, TypeError) as exc:
                raise GitHubError("Incomplete backup history from GitHub.") from exc
            if not (isinstance(date, str) and all(
                isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) for value in (revision, tree)
            )):
                raise GitHubError("Invalid backup version from GitHub.")
            versions.append({"revision": revision, "tree": tree, "date": date})
        return versions

    def fetch_remote_device_snapshot(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        branch: str,
        remote_device_id: str,
        root_tree_sha: str | None = None,
    ) -> dict[str, Any]:
        self.assert_private_repo(token, owner, repo)
        if root_tree_sha is None:
            _, root_tree_sha = self.get_branch_head(token, owner, repo, branch)
        if not root_tree_sha:
            raise GitHubError(f"Repository {owner}/{repo} has no commits yet.")

        tree = self.get_recursive_tree(token, owner, repo, root_tree_sha)
        prefix = f"devices/{remote_device_id}/"
        for item in tree:
            if item.get("type") == "blob" and item.get("path") == f"{prefix}device.json":
                raw = self.get_blob_bytes(token, owner, repo, str(item["sha"]))
                device_manifest = self._read_manifest(raw, item["path"])
                device_manifest["device_id"] = remote_device_id
                break
        else:
            raise GitHubError("This device backup was not found. Refresh the device list and try again.")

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
