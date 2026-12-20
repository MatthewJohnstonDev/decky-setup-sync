from __future__ import annotations

import base64
import hashlib
import io
import json
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from py_modules.config import DeckyPaths
from py_modules.github_client import GitHubClient, compute_git_blob_sha1


def make_plugin_zip(folder_name: str, *, plugin_json: dict[str, Any], package_json: dict[str, Any], extra_files: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{folder_name}/plugin.json", json.dumps(plugin_json, indent=2))
        zf.writestr(f"{folder_name}/package.json", json.dumps(package_json, indent=2))
        zf.writestr(f"{folder_name}/dist/index.js", "export default function() { return {}; }\n")
        for rel, content in (extra_files or {}).items():
            zf.writestr(f"{folder_name}/{rel}", content)
    return buf.getvalue()


def create_mock_deck_paths(root: Path) -> DeckyPaths:
    user_home = root / "home" / "deck"
    decky_home = user_home / "homebrew"
    plugin_dir = decky_home / "plugins" / "decky-sync"
    settings_dir = decky_home / "settings" / "decky-sync"
    runtime_dir = decky_home / "data" / "decky-sync"
    for d in (decky_home / "plugins", decky_home / "settings", plugin_dir, settings_dir, runtime_dir):
        d.mkdir(parents=True, exist_ok=True)
    return DeckyPaths(
        decky_home=decky_home,
        plugin_dir=plugin_dir,
        settings_dir=settings_dir,
        runtime_dir=runtime_dir,
        user_home=user_home,
    )


def populate_mock_deck_a(paths: DeckyPaths) -> None:
    """Populate Device A (Steam Deck OLED / Galileo) with store, root, sideloaded & self plugins."""
    # 1. CSS Loader (Store + root)
    css_dir = paths.plugins_dir / "SDH-CssLoader"
    css_dir.mkdir(parents=True, exist_ok=True)
    (css_dir / "plugin.json").write_text(
        json.dumps({"name": "CSS Loader", "author": "SuchMemeManySkill", "flags": ["root"]}),
        encoding="utf-8",
    )
    (css_dir / "package.json").write_text(
        json.dumps({"name": "sdh-cssloader", "version": "2.1.3"}),
        encoding="utf-8",
    )
    css_settings = paths.all_settings_dir / "SDH-CssLoader"
    css_settings.mkdir(parents=True, exist_ok=True)
    (css_settings / "config.json").write_text(
        json.dumps({"theme": "CleanDeck", "watch": True}),
        encoding="utf-8",
    )

    # 2. PowerTools (Store + root + hardware_sensitive)
    pt_dir = paths.plugins_dir / "PowerTools"
    pt_dir.mkdir(parents=True, exist_ok=True)
    (pt_dir / "plugin.json").write_text(
        json.dumps({"name": "PowerTools", "author": "NGnius", "flags": ["root"]}),
        encoding="utf-8",
    )
    (pt_dir / "package.json").write_text(
        json.dumps({"name": "powertools", "version": "1.5.0"}),
        encoding="utf-8",
    )
    pt_settings = paths.all_settings_dir / "PowerTools"
    pt_settings.mkdir(parents=True, exist_ok=True)
    (pt_settings / "profiles.json").write_text(
        json.dumps({"tdp_limit": 15, "smt": False}),
        encoding="utf-8",
    )

    # 3. Custom Sideload Plugin (not on Store)
    custom_dir = paths.plugins_dir / "Custom-Sideload-Tool"
    custom_dir.mkdir(parents=True, exist_ok=True)
    (custom_dir / "plugin.json").write_text(
        json.dumps({"name": "Custom Sideload Tool", "author": "LocalDev", "flags": []}),
        encoding="utf-8",
    )
    (custom_dir / "package.json").write_text(
        json.dumps({"name": "custom-sideload-tool", "version": "0.9.1"}),
        encoding="utf-8",
    )
    (custom_dir / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
    (custom_dir / "__pycache__").mkdir(exist_ok=True)
    (custom_dir / "__pycache__" / "junk.pyc").write_bytes(b"bytecode")
    custom_settings = paths.all_settings_dir / "custom-sideload-tool"
    custom_settings.mkdir(parents=True, exist_ok=True)
    (custom_settings / "settings.json").write_text(
        json.dumps({"api_key": "secret-user-key-123"}),
        encoding="utf-8",
    )

    # 4. Self folder (must ALWAYS be skipped by scanner)
    (paths.plugin_dir / "plugin.json").write_text(
        json.dumps({"name": "Decky Sync", "author": "MatthewJohnstonDev", "flags": ["root"]}),
        encoding="utf-8",
    )
    (paths.plugin_dir / "package.json").write_text(
        json.dumps({"name": "decky-sync", "version": "1.0.0"}),
        encoding="utf-8",
    )


def populate_mock_deck_b(paths: DeckyPaths) -> None:
    """Populate Device B (Steam Deck LCD / Jupiter) with older CSS Loader + a Local-Only plugin."""
    css_dir = paths.plugins_dir / "SDH-CssLoader"
    css_dir.mkdir(parents=True, exist_ok=True)
    (css_dir / "plugin.json").write_text(
        json.dumps({"name": "CSS Loader", "author": "SuchMemeManySkill", "flags": ["root"]}),
        encoding="utf-8",
    )
    (css_dir / "package.json").write_text(
        json.dumps({"name": "sdh-cssloader", "version": "2.0.0"}),
        encoding="utf-8",
    )
    css_settings = paths.all_settings_dir / "SDH-CssLoader"
    css_settings.mkdir(parents=True, exist_ok=True)
    (css_settings / "config.json").write_text(
        json.dumps({"theme": "ClassicLCD", "watch": False}),
        encoding="utf-8",
    )

    local_only = paths.plugins_dir / "Local-Only-Helper"
    local_only.mkdir(parents=True, exist_ok=True)
    (local_only / "plugin.json").write_text(
        json.dumps({"name": "Local Only Helper", "author": "DeckUser", "flags": []}),
        encoding="utf-8",
    )
    (local_only / "package.json").write_text(
        json.dumps({"name": "local-only-helper", "version": "1.0.2"}),
        encoding="utf-8",
    )


def build_mock_store_artifacts() -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    css_zip = make_plugin_zip(
        "SDH-CssLoader",
        plugin_json={"name": "CSS Loader", "author": "SuchMemeManySkill", "flags": ["root"]},
        package_json={"name": "sdh-cssloader", "version": "2.1.3"},
        extra_files={"main.py": b"class Plugin: pass\n"},
    )
    css_sha = hashlib.sha256(css_zip).hexdigest()

    pt_zip = make_plugin_zip(
        "PowerTools",
        plugin_json={"name": "PowerTools", "author": "NGnius", "flags": ["root"]},
        package_json={"name": "powertools", "version": "1.5.0"},
        extra_files={"main.py": b"class Plugin: pass\n"},
    )
    pt_sha = hashlib.sha256(pt_zip).hexdigest()

    catalog = [
        {
            "name": "CSS Loader",
            "source": "https://github.com/DeckThemes/SDH-CssLoader",
            "versions": [
                {
                    "name": "2.1.3",
                    "hash": css_sha,
                    "artifact": f"https://mock.deckbrew.xyz/{css_sha}.zip",
                }
            ],
        },
        {
            "name": "PowerTools",
            "source": "https://github.com/NGnius/PowerTools",
            "versions": [
                {
                    "name": "1.5.0",
                    "hash": pt_sha,
                    "artifact": f"https://mock.deckbrew.xyz/{pt_sha}.zip",
                }
            ],
        },
    ]
    artifacts = {
        f"https://mock.deckbrew.xyz/{css_sha}.zip": css_zip,
        f"https://mock.deckbrew.xyz/{pt_sha}.zip": pt_zip,
    }
    return catalog, artifacts


class MockGitHubServer:
    """In-memory GitHub REST + OAuth Device Flow + Git Trees simulator."""

    def __init__(self, username: str = "testdeckuser", valid_token: str = "ghp_mock_secret") -> None:
        self.username = username
        self.valid_token = valid_token
        self.repos: dict[str, dict[str, Any]] = {}
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, list[dict[str, Any]]] = {}
        self.commits: dict[str, dict[str, Any]] = {}
        self.refs: dict[str, dict[str, str]] = {}
        self.device_codes: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def add_repo(self, owner: str, name: str, *, private: bool, auto_init: bool = True) -> None:
        key = f"{owner}/{name}"
        self.repos[key] = {
            "name": name,
            "full_name": key,
            "owner": {"login": owner},
            "private": private,
            "default_branch": "main",
            "html_url": f"https://github.com/{key}",
        }
        if auto_init:
            readme = b"# Vault\n"
            blob_sha = compute_git_blob_sha1(readme)
            self.blobs[blob_sha] = readme
            tree_sha = self._next_sha("tree")
            self.trees[tree_sha] = [
                {"path": "README.md", "mode": "100644", "type": "blob", "sha": blob_sha, "size": len(readme)}
            ]
            commit_sha = self._next_sha("commit")
            self.commits[commit_sha] = {"sha": commit_sha, "tree": {"sha": tree_sha}, "parents": []}
            self.refs[f"{key}:main"] = {"sha": commit_sha}

    def authorize_device_code(self, device_code: str) -> None:
        if device_code in self.device_codes:
            self.device_codes[device_code]["authorized"] = True

    def _next_sha(self, prefix: str) -> str:
        self._seq += 1
        return hashlib.sha1(f"{prefix}:{self._seq}".encode("utf-8")).hexdigest()

    def _json_response(self, status: int, payload: Any) -> tuple[int, bytes]:
        return status, json.dumps(payload).encode("utf-8")

    def transport(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, bytes]:
        # OAuth Device Flow endpoints
        if url == "https://github.com/login/device/code":
            code = "dev_code_123"
            self.device_codes[code] = {"authorized": False, "polls": 0}
            return self._json_response(
                200,
                {
                    "device_code": code,
                    "user_code": "ABCD-1234",
                    "verification_uri": "https://github.com/login/device",
                    "expires_in": 900,
                    "interval": 5,
                },
            )

        if url == "https://github.com/login/oauth/access_token":
            state = self.device_codes.get("dev_code_123")
            if not state:
                return self._json_response(200, {"error": "expired_token"})
            state["polls"] += 1
            if not state["authorized"]:
                return self._json_response(200, {"error": "authorization_pending"})
            return self._json_response(
                200, {"access_token": self.valid_token, "token_type": "bearer"}
            )

        # Auth check for API routes
        auth_header = headers.get("Authorization", "")
        if auth_header != f"Bearer {self.valid_token}":
            return self._json_response(401, {"message": "Bad credentials"})

        path = url.replace("https://api.github.com", "")
        if path == "/user":
            return self._json_response(200, {"login": self.username, "name": self.username})

        if path.startswith("/user/repos") and method == "GET":
            privs = [r for r in self.repos.values() if r["private"] is True]
            return self._json_response(200, privs)

        if path == "/user/repos" and method == "POST":
            data = json.loads((body or b"{}").decode("utf-8"))
            name = data["name"]
            self.add_repo(
                self.username,
                name,
                private=bool(data.get("private", False)),
                auto_init=bool(data.get("auto_init", True)),
            )
            return self._json_response(201, self.repos[f"{self.username}/{name}"])

        # Repo-scoped routes
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[0] == "repos":
            owner, repo = parts[1], parts[2]
            key = f"{owner}/{repo}"
            sub = parts[3:]

            if not sub and method == "GET":
                if key not in self.repos:
                    return self._json_response(404, {"message": "Not Found"})
                return self._json_response(200, self.repos[key])

            if key not in self.repos:
                return self._json_response(404, {"message": "Not Found"})

            if len(sub) == 1 and sub[0].startswith("commits?") and method == "GET":
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                ref = query["sha"][0]
                prefix = query["path"][0].rstrip("/") + "/"
                current = self.refs.get(f"{key}:{ref}", {}).get("sha", ref)
                if current not in self.commits:
                    return self._json_response(409, {"message": "Git Repository is empty."})

                def device_files(sha):
                    if not sha:
                        return {}
                    entries = self.trees[self.commits[sha]["tree"]["sha"]]
                    return {entry["path"]: entry["sha"] for entry in entries if entry["path"].startswith(prefix)}

                rows = []
                while current and len(rows) < int(query["per_page"][0]):
                    commit = self.commits[current]
                    parent = commit["parents"][0] if commit["parents"] else None
                    if device_files(current) != device_files(parent):
                        rows.append({"sha": current, "commit": {
                            "tree": commit["tree"], "message": commit.get("message"),
                            "committer": {"date": "2026-12-20T11:00:00Z"},
                        }})
                    current = parent
                return self._json_response(200, rows)

            if sub[:2] == ["contents"] or (len(sub) == 2 and sub[0] == "contents" and method == "PUT"):
                data = json.loads((body or b"{}").decode("utf-8"))
                raw = base64.b64decode(data["content"])
                blob_sha = compute_git_blob_sha1(raw)
                self.blobs[blob_sha] = raw
                tree_sha = self._next_sha("tree")
                self.trees[tree_sha] = [
                    {"path": sub[1], "mode": "100644", "type": "blob", "sha": blob_sha, "size": len(raw)}
                ]
                commit_sha = self._next_sha("commit")
                self.commits[commit_sha] = {"sha": commit_sha, "tree": {"sha": tree_sha}, "parents": []}
                self.refs[f"{key}:{data.get('branch', 'main')}"] = {"sha": commit_sha}
                return self._json_response(201, {"commit": {"sha": commit_sha}})

            if len(sub) == 4 and sub[0] == "git" and sub[1] in ("ref", "refs") and sub[2] == "heads":
                branch = sub[3]
                if method == "GET":
                    ref = self.refs.get(f"{key}:{branch}")
                    if not ref:
                        return self._json_response(404, {"message": "Not Found"})
                    return self._json_response(200, {"object": {"sha": ref["sha"]}})
                if method == "PATCH":
                    data = json.loads((body or b"{}").decode("utf-8"))
                    current = self.refs[f"{key}:{branch}"]["sha"]
                    if data.get("force"):
                        raise AssertionError("Backups must never force a branch update")
                    if current != data["sha"] and current not in self.commits[data["sha"]]["parents"]:
                        return self._json_response(422, {"message": "Update is not a fast forward"})
                    self.refs[f"{key}:{branch}"] = {"sha": data["sha"]}
                    return self._json_response(200, {"object": {"sha": data["sha"]}})

            if len(sub) == 3 and sub[0] == "git" and sub[1] == "commits" and method == "GET":
                commit = self.commits.get(sub[2])
                if not commit:
                    return self._json_response(404, {"message": "Not Found"})
                return self._json_response(200, commit)

            if sub == ["git", "commits"] and method == "POST":
                data = json.loads((body or b"{}").decode("utf-8"))
                commit_sha = self._next_sha("commit")
                self.commits[commit_sha] = {
                    "sha": commit_sha,
                    "message": data["message"],
                    "tree": {"sha": data["tree"]},
                    "parents": data.get("parents", []),
                }
                return self._json_response(201, self.commits[commit_sha])

            if len(sub) >= 3 and sub[0] == "git" and sub[1] == "trees" and method == "GET":
                tree_id = sub[2].split("?")[0]
                entries = self.trees.get(tree_id)
                if entries is None:
                    return self._json_response(404, {"message": "Not Found"})
                return self._json_response(200, {"sha": tree_id, "tree": entries})

            if sub == ["git", "trees"] and method == "POST":
                data = json.loads((body or b"{}").decode("utf-8"))
                tree_sha = self._next_sha("tree")
                enriched = {entry["path"]: entry for entry in self.trees[data["base_tree"]]}
                for item in data["tree"]:
                    entry = dict(item)
                    if entry["sha"] is None:
                        del enriched[entry["path"]]
                        continue
                    if entry.get("sha") in self.blobs:
                        entry["size"] = len(self.blobs[entry["sha"]])
                    enriched[entry["path"]] = entry
                self.trees[tree_sha] = list(enriched.values())
                return self._json_response(201, {"sha": tree_sha, "tree": self.trees[tree_sha]})

            if sub == ["git", "blobs"] and method == "POST":
                data = json.loads((body or b"{}").decode("utf-8"))
                raw = base64.b64decode(data["content"])
                sha = compute_git_blob_sha1(raw)
                self.blobs[sha] = raw
                return self._json_response(201, {"sha": sha})

            if len(sub) == 3 and sub[0] == "git" and sub[1] == "blobs" and method == "GET":
                raw = self.blobs.get(sub[2])
                if raw is None:
                    return self._json_response(404, {"message": "Not Found"})
                return self._json_response(
                    200,
                    {"sha": sub[2], "encoding": "base64", "content": base64.b64encode(raw).decode("ascii")},
                )

        return self._json_response(404, {"message": f"Unhandled mock route: {method} {path}"})

    def client(self) -> GitHubClient:
        return GitHubClient(transport=self.transport)
