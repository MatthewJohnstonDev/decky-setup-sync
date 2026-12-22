from __future__ import annotations

import json
import os
import platform
import re
import secrets
import socket
import ssl
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import schedule

VAULT_SCHEMA_VERSION = 2
DEFAULT_REPO_NAME = "decky-sync-vault"
DEFAULT_REPO_BRANCH = "main"
# Set this to your GitHub OAuth App Client ID (with Device Flow enabled) to pre-configure QR sign-in.
DEFAULT_GITHUB_CLIENT_ID = ""
USER_AGENT = "DeckySync/1.0 (+https://github.com/MatthewJohnstonDev/decky-setup-sync)"
MAX_BLOB_BYTES = 45 * 1024 * 1024  # Safe margin below GitHub's 50 MB blob limit

# Decky recursively gives the host user ownership of data/ at startup.
# Keep privileged import state in a reserved, non-plugin directory instead.
IMPORT_STATE_DIR = ".decky-sync"
ROLLBACK_ARCHIVE = "local-rollback.tar.gz"

SELF_PLUGIN_NAMES = {
    IMPORT_STATE_DIR,
    "decky-sync",
    "decky sync",
    "deckysync",
}

HARDWARE_SENSITIVE_KEYWORDS = (
    "powertools",
    "simpledeckytdp",
    "decky-undervolt",
    "undervolt",
    "ryzenadj",
    "fantasti",
    "fanta",
    "tdp",
    "refresh-rate",
    "decky-framegen",
)


def hardware_sensitive(*names: str) -> bool:
    labels = " ".join(names).lower()
    return any(keyword in labels for keyword in HARDWARE_SENSITIVE_KEYWORDS) or any(
        re.sub("[^a-z0-9]", "", name.lower()) in ("batterytracker", "deckybatterytracker", "sdhbatterytracker")
        for name in names
    )


def valid_store_artifact(url: str, digest: str) -> bool:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return bool(parsed.scheme == "https" and parsed.hostname and re.fullmatch(r"[0-9a-fA-F]{64}", digest))


def slugify_device_id(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9-]+", "-", (value or "").strip().lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned or "steamos-device"


_SSL_CONTEXT: ssl.SSLContext | None = None
SYSTEM_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/ssl/cert.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
)


def build_ssl_context() -> ssl.SSLContext:
    """Build a verified SSLContext using certifi or SteamOS/Linux CA bundles."""
    global _SSL_CONTEXT
    if _SSL_CONTEXT is not None:
        return _SSL_CONTEXT

    candidates: list[str] = []
    try:
        import certifi  # type: ignore

        where = certifi.where()
        if where:
            candidates.append(where)
    except Exception:
        pass

    env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
    if env_ca:
        candidates.append(env_ca)

    candidates.extend(SYSTEM_CA_BUNDLES)

    for ca_path in candidates:
        try:
            if Path(ca_path).is_file():
                _SSL_CONTEXT = ssl.create_default_context(cafile=ca_path)
                return _SSL_CONTEXT
        except OSError:
            continue

    _SSL_CONTEXT = ssl.create_default_context()
    return _SSL_CONTEXT


def detect_hardware_product() -> str:
    dmi_path = Path("/sys/devices/virtual/dmi/id/product_name")
    try:
        if dmi_path.is_file():
            text = dmi_path.read_text(encoding="utf-8", errors="ignore").strip()
            if text:
                return text
    except OSError:
        pass
    machine = platform.machine()
    return machine or "Unknown"


def detect_steamos_version() -> str:
    os_release = Path("/etc/os-release")
    try:
        if os_release.is_file():
            content = os_release.read_text(encoding="utf-8", errors="ignore")
            kv: dict[str, str] = {}
            for line in content.splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    kv[k.strip()] = v.strip().strip('"')
            if kv.get("VERSION_ID"):
                return kv["VERSION_ID"]
            if kv.get("BUILD_ID"):
                return kv["BUILD_ID"]
            if kv.get("PRETTY_NAME"):
                return kv["PRETTY_NAME"]
    except OSError:
        pass
    return f"{platform.system()} {platform.release()}".strip()


def detect_decky_version(decky_home: Path) -> str:
    env_ver = os.environ.get("DECKY_VERSION", "").strip()
    if env_ver:
        return env_ver
    loader_ver = decky_home / "services" / ".loader.version"
    try:
        if loader_ver.is_file():
            text = loader_ver.read_text(encoding="utf-8", errors="ignore").strip()
            if text:
                return text
    except OSError:
        pass
    return "3.x"


def default_device_id(hardware_product: str | None = None) -> str:
    return f"{_device_slug(hardware_product)}-{secrets.token_hex(5)}"


def _device_slug(hardware_product: str | None) -> str:
    hw = (hardware_product or detect_hardware_product()).strip()
    hw_lower = hw.lower()
    host = socket.gethostname().strip()
    host_lower = host.lower()
    if host_lower in ("", "localhost", "localhost.localdomain", "steamdeck"):
        if "galileo" in hw_lower:
            return "steam-deck-oled"
        if "jupiter" in hw_lower:
            return "steam-deck-lcd"
        if hw and hw_lower != "unknown":
            return slugify_device_id(hw)
        return "steam-deck"
    return slugify_device_id(host)


def default_display_name(hardware_product: str | None = None) -> str:
    hw = (hardware_product or detect_hardware_product()).strip()
    hw_lower = hw.lower()
    host = socket.gethostname().strip()
    if "galileo" in hw_lower and host.lower() in ("", "localhost", "steamdeck"):
        return "Steam Deck OLED"
    if "jupiter" in hw_lower and host.lower() in ("", "localhost", "steamdeck"):
        return "Steam Deck LCD"
    return host or (hw if hw != "Unknown" else "SteamOS Device")


@dataclass(frozen=True)
class DeckyPaths:
    decky_home: Path
    plugin_dir: Path
    settings_dir: Path
    runtime_dir: Path
    user_home: Path

    @classmethod
    def from_env(
        cls,
        decky_home: str | Path | None = None,
        plugin_dir: str | Path | None = None,
        settings_dir: str | Path | None = None,
        runtime_dir: str | Path | None = None,
        user_home: str | Path | None = None,
    ) -> "DeckyPaths":
        resolved_user_home = Path(
            user_home
            or os.environ.get("DECKY_USER_HOME")
            or Path.home()
        )
        resolved_home = Path(
            decky_home
            or os.environ.get("DECKY_HOME")
            or (resolved_user_home / "homebrew")
        )
        resolved_plugin_dir = Path(
            plugin_dir
            or os.environ.get("DECKY_PLUGIN_DIR")
            or (resolved_home / "plugins" / "decky-sync")
        )
        resolved_settings_dir = Path(
            settings_dir
            or os.environ.get("DECKY_PLUGIN_SETTINGS_DIR")
            or (resolved_home / "settings" / "decky-sync")
        )
        resolved_runtime_dir = Path(
            runtime_dir
            or os.environ.get("DECKY_PLUGIN_RUNTIME_DIR")
            or (resolved_home / "data" / "decky-sync")
        )
        return cls(
            decky_home=resolved_home,
            plugin_dir=resolved_plugin_dir,
            settings_dir=resolved_settings_dir,
            runtime_dir=resolved_runtime_dir,
            user_home=resolved_user_home,
        )

    @property
    def plugins_dir(self) -> Path:
        return self.decky_home / "plugins"

    @property
    def all_settings_dir(self) -> Path:
        return self.decky_home / "settings"

    @property
    def rollback_archive_path(self) -> Path:
        return self.plugins_dir / IMPORT_STATE_DIR / ROLLBACK_ARCHIVE

    def rollback_available(self) -> bool:
        try:
            return (
                trusted_directory(self.plugins_dir.lstat())
                and trusted_directory(self.rollback_archive_path.parent.lstat(), private=True)
                and trusted_archive(self.rollback_archive_path.lstat())
            )
        except OSError:
            return False

    @property
    def receipt_path(self) -> Path:
        return self.runtime_dir / "last_pull_receipt.json"

    @property
    def recovery_path(self) -> Path:
        """Says where recovery files are, until the user dismisses it."""
        return self.runtime_dir / "recovery_needed.json"

    @property
    def config_path(self) -> Path:
        return self.settings_dir / "decky-sync-config.json"

    @property
    def auth_path(self) -> Path:
        return self.settings_dir / "decky-sync-auth.json"


def trusted_directory(info: os.stat_result, *, private: bool = False) -> bool:
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        return False
    mode = stat.S_IMODE(info.st_mode)
    return mode == 0o700 if private else not (mode & 0o022)


def trusted_archive(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
        and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
    )


def atomic_write_json(path: Path, data: Any, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=False)
            handle.write("\n")
        if mode is not None and os.name == "posix":
            try:
                os.chmod(tmp_path, mode)
            except OSError:
                pass
        os.replace(tmp_path, path)
        if mode is not None and os.name == "posix":
            try:
                os.chmod(path, mode)
            except OSError:
                pass
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def read_json_file(path: Path, default: Any) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # Includes invalid JSON and invalid UTF-8.
        pass
    return default


class ConfigStore:
    """Manages plugin settings and isolated GitHub authentication credentials."""

    def __init__(
        self,
        paths: DeckyPaths,
        hardware_product: str | None = None,
        steamos_version: str | None = None,
        decky_version: str | None = None,
    ) -> None:
        self.paths = paths
        self.hardware_product = hardware_product or detect_hardware_product()
        self._initial_device_id = default_device_id(self.hardware_product)
        # RPCs run in separate worker threads. Serialize every read-modify-write
        # of config.json so persisting a new device ID cannot drop a save.
        self._config_lock = threading.RLock()
        self.steamos_version = steamos_version or detect_steamos_version()
        self.decky_version = decky_version or detect_decky_version(paths.decky_home)

    def _default_config(self) -> dict[str, Any]:
        return {
            "device_id": self._initial_device_id,
            "display_name": default_display_name(self.hardware_product),
            "repo_owner": "",
            "repo_name": DEFAULT_REPO_NAME,
            "repo_branch": DEFAULT_REPO_BRANCH,
            "repo_private_verified": False,
            "oauth_client_id": DEFAULT_GITHUB_CLIENT_ID,
            "last_pushed_at": "",
            "last_backup_count": None,
            "last_backup_warnings": 0,
            "device_digest": "",
            "excluded_plugins": [],
            "include_heroic": False,
            "automatic": schedule.DEFAULTS.copy(),
            "backup_state": {},
            "config_reset": False,
        }

    @staticmethod
    def _damaged(stored: Any) -> bool:
        # A malformed exclusion list must not turn into "back up everything".
        excluded = stored.get("excluded_plugins", []) if isinstance(stored, dict) else None
        return not isinstance(excluded, list) or not all(isinstance(name, str) for name in excluded)

    def _replace_damaged_config(self, *, saving: bool) -> dict[str, Any]:
        """Start over after a damaged config.json, keeping the old file beside it."""
        path = self.paths.config_path
        # The flag stays until a backup succeeds, because the plugin exclusions are gone too.
        fresh = {"device_id": self._initial_device_id, "config_reset": True}
        saved = path.with_name(f"{path.stem}.damaged-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.json")
        try:
            # Link instead of renaming, so an interruption never leaves config.json missing.
            os.link(path, saved)
            try:
                atomic_write_json(path, fresh, mode=0o600)
            except OSError:
                saved.unlink()
                raise
        except OSError:
            # Status must still work, but a save would overwrite the only copy.
            if saving:
                raise
        return fresh

    def load_config(self) -> dict[str, Any]:
        with self._config_lock:
            return self._load_config()

    def _load_config(self, *, saving: bool = False) -> dict[str, Any]:
        cfg = self._default_config()
        stored: Any = None
        try:
            stored = json.loads(self.paths.config_path.read_text(encoding="utf-8"))
            damaged = self._damaged(stored)
        except FileNotFoundError:
            stored, damaged = {}, False
        except OSError:
            if saving:
                raise
            damaged = False  # Unreadable is not proof of damage. Leave the file alone.
        except ValueError:
            damaged = True
        if damaged:
            stored = self._replace_damaged_config(saving=saving)
        if isinstance(stored, dict):
            for key in cfg:
                if key in stored and stored[key] is not None:
                    cfg[key] = stored[key]
            if not str(stored.get("device_id") or "").strip():
                cfg["device_id"] = self._initial_device_id
                # Persist the generated ID before the first backup, even across restarts.
                # A read-only status call must still work if settings are not writable.
                try:
                    atomic_write_json(self.paths.config_path, {**stored, "device_id": cfg["device_id"]}, mode=0o600)
                except OSError:
                    pass
        cfg["device_id"] = slugify_device_id(str(cfg["device_id"]))
        cfg["automatic"] = schedule.preferences(cfg["automatic"])
        state = cfg["backup_state"]
        if not isinstance(state, dict) or any(type(state.get(k, 0)) is not int or state.get(k, 0) < 0
                                              for k in ("checked_at", "retry_at", "failures", "qam_requested")):
            cfg["backup_state"] = {}
        return cfg

    def save_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._config_lock:
            return self._save_config(updates)

    def queue_qam_check(self) -> bool:
        with self._config_lock:
            cfg = self._load_config()
            prefs = cfg["automatic"]
            if not prefs["enabled"] or prefs["trigger"] == "schedule" or not cfg["repo_private_verified"]:
                return False
            state = cfg["backup_state"]
            state["qam_requested"] = time.time_ns()
            if not state.get("failures"):
                state.pop("message", None)
            self._save_config({"backup_state": state})
            return True

    def record_backup(self, snapshot: dict[str, Any], updates: dict[str, Any]) -> None:
        # Never apply an in-flight upload's result to a different vault or a signed-out device.
        with self._config_lock:
            current = self._load_config()
            if all(current[k] == snapshot[k] for k in (
                "repo_owner", "repo_name", "repo_branch", "device_id", "repo_private_verified",
                "excluded_plugins", "include_heroic",
            )):
                # A close during an upload needs another scan, even if this upload succeeds.
                pending = current["backup_state"].get("qam_requested")
                if pending and pending != snapshot["backup_state"].get("qam_requested"):
                    updates["backup_state"]["qam_requested"] = pending
                prefs = current["automatic"]
                if not prefs["enabled"] or prefs["trigger"] != snapshot["automatic"]["trigger"]:
                    updates.pop("backup_state", None)
                self._save_config(updates)

    def _save_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = self._load_config(saving=True)
        destination = ("repo_owner", "repo_name", "repo_branch", "device_id")
        previous = tuple(cfg[k] for k in destination)
        for key in (
            "device_id",
            "display_name",
            "repo_owner",
            "repo_name",
            "repo_branch",
            "repo_private_verified",
            "oauth_client_id",
            "last_pushed_at",
            "last_backup_count",
            "last_backup_warnings",
            "device_digest",
            "excluded_plugins",
            "include_heroic",
            "backup_state",
            "config_reset",
        ):
            if key in updates and updates[key] is not None:
                cfg[key] = updates[key]
        cfg["device_id"] = slugify_device_id(str(cfg["device_id"]))
        cfg["display_name"] = str(cfg["display_name"]).strip() or cfg["device_id"]
        if not isinstance(cfg["excluded_plugins"], list):
            cfg["excluded_plugins"] = []
        if "automatic" in updates:
            old_trigger = cfg["automatic"]["trigger"]
            cfg["automatic"] = schedule.preferences(updates["automatic"])
            if not cfg["automatic"]["enabled"] or cfg["automatic"]["trigger"] != old_trigger:
                cfg["backup_state"] = {}
        if previous != tuple(cfg[k] for k in destination):
            cfg["last_pushed_at"] = ""
            cfg["last_backup_count"] = None
            cfg["last_backup_warnings"] = 0
            cfg["device_digest"] = ""
            cfg["backup_state"] = {}
            cfg["automatic"]["enabled"] = False
        atomic_write_json(self.paths.config_path, cfg, mode=0o600)
        return cfg

    def load_auth(self) -> dict[str, Any]:
        stored = read_json_file(self.paths.auth_path, {})
        if not isinstance(stored, dict):
            stored = {}
        return {
            "access_token": str(stored.get("access_token", "")),
            "token_type": str(stored.get("token_type", "bearer")),
            "username": str(stored.get("username", "")),
            "avatar_url": str(stored.get("avatar_url", "")),
            "auth_mode": str(stored.get("auth_mode", "")),
        }

    def save_auth(
        self,
        *,
        access_token: str,
        username: str,
        auth_mode: str,
        token_type: str = "bearer",
        avatar_url: str = "",
    ) -> dict[str, Any]:
        payload = {
            "access_token": access_token.strip(),
            "token_type": token_type or "bearer",
            "username": username.strip(),
            "avatar_url": avatar_url.strip(),
            "auth_mode": auth_mode,
        }
        atomic_write_json(self.paths.auth_path, payload, mode=0o600)
        return payload

    def clear_auth(self) -> None:
        try:
            self.paths.auth_path.unlink(missing_ok=True)
        except OSError:
            pass
        self.save_config({
            "repo_private_verified": False,
            "automatic": {**self.load_config()["automatic"], "enabled": False},
        })

    def _undo_info(self, operation: dict[str, str] | None) -> dict[str, Any] | None:
        """Describe the archive Undo would restore. Name an import only if it made that archive."""
        try:
            if not self.paths.rollback_available():
                return None
            saved = self.paths.rollback_archive_path.stat().st_mtime
        except OSError:
            return None
        info: dict[str, Any] = {
            "saved_at": datetime.fromtimestamp(saved, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "import": None,
        }
        try:
            # Receipts drop the fraction of a second. Each one is written after its own archive.
            finished = datetime.fromisoformat((operation or {}).get("completed_at", "")).timestamp() + 1
        except (ValueError, OverflowError):
            return info
        if operation and finished > saved:
            if operation.get("action") == "rollback":
                return None  # Already used.
            info["import"] = operation
        return info

    def get_public_status(self) -> dict[str, Any]:
        cfg = self.load_config()
        auth = self.load_auth()
        receipt = read_json_file(self.paths.receipt_path, None)
        pending_receipt = receipt if isinstance(receipt, dict) and not receipt.get("acknowledged", False) else None
        state = cfg["backup_state"]
        missing = state.get("missing")
        last_operation = None
        if isinstance(receipt, dict):
            last_operation = {key: receipt[key] for key in (
                "action", "completed_at", "source_display_name", "source_device_id", "source_revision",
            ) if isinstance(receipt.get(key), str)}
        undo = self._undo_info(last_operation)
        downloads = self.paths.user_home / "Downloads"
        repo_configured = bool(cfg["repo_owner"] and cfg["repo_name"] and cfg["repo_private_verified"])
        return {
            "device_id": cfg["device_id"],
            "display_name": cfg["display_name"],
            "hardware_product": self.hardware_product,
            "steamos_version": self.steamos_version,
            "decky_version": self.decky_version,
            "last_pushed_at": cfg["last_pushed_at"],
            "excluded_plugins": cfg["excluded_plugins"],
            "include_heroic": cfg["include_heroic"] is True,
            "automatic": cfg["automatic"],
            "next_check": schedule.next_check(cfg),
            "config_reset": cfg["config_reset"] is True,
            "backup_message": state.get("message", ""),
            "backup_failed": bool(state.get("failures")),
            "backup_review": bool(state.get("review")),
            "missing_plugins": [p for p in missing if isinstance(p, str)] if isinstance(missing, list) else [],
            "last_checked": state.get("observed_at", state.get("checked_at", 0)),
            "last_backup_count": cfg["last_backup_count"],
            "last_backup_warnings": cfg["last_backup_warnings"],
            "last_operation": last_operation,
            "authenticated": bool(auth["access_token"]),
            "username": auth["username"],
            "auth_mode": auth["auth_mode"],
            "repo_owner": cfg["repo_owner"],
            "repo_name": cfg["repo_name"],
            "repo_branch": cfg["repo_branch"],
            "repo_private_verified": bool(cfg["repo_private_verified"]),
            "repo_configured": repo_configured,
            "oauth_client_id": cfg["oauth_client_id"],
            "has_default_client_id": bool(DEFAULT_GITHUB_CLIENT_ID),
            "downloads_dir": str(downloads if downloads.is_dir() else self.paths.user_home),
            "rollback_available": undo is not None,
            "undo": undo,
            "pending_receipt": pending_receipt,
        }
