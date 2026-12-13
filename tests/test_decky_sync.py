from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import DeckySyncService
from py_modules.config import MAX_BLOB_BYTES
from py_modules.github_client import compute_git_blob_sha1
from py_modules.installer import InstallError, apply_pull_plan, safe_extract_zip
from py_modules.packager import build_device_snapshot_files
from tests.mock_harness import (
    MockGitHubServer,
    build_mock_store_artifacts,
    create_mock_deck_paths,
    populate_mock_deck_a,
    populate_mock_deck_b,
)


class DeckySyncTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.catalog, self.artifacts = build_mock_store_artifacts()
        self.gh_server = MockGitHubServer()

        def store_opener(req, timeout):
            return json.dumps(self.catalog).encode("utf-8")

        def download_fn(url: str, timeout: float) -> bytes:
            if url not in self.artifacts:
                raise RuntimeError(f"Unknown artifact URL: {url}")
            return self.artifacts[url]

        self.store_opener = store_opener
        self.download_fn = download_fn

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _backup_pair(self):
        source = self._new_service("source", "Galileo")
        target = self._new_service("target", "Galileo")
        populate_mock_deck_a(source.paths)
        populate_mock_deck_b(target.paths)
        for service in (source, target):
            self.assertTrue(service.quick_connect_pat("ghp_mock_secret")["ok"])
        self.assertTrue(source.push_snapshot()["ok"])
        return source, target

    def _new_service(self, name: str, hardware: str) -> DeckySyncService:
        paths = create_mock_deck_paths(self.tmp_path / name)
        svc = DeckySyncService(
            paths=paths,
            github_client=self.gh_server.client(),
            store_opener=self.store_opener,
            download_fn=self.download_fn,
            hardware_product=hardware,
            steamos_version="3.6",
            decky_version="3.1.0",
        )
        svc.update_device_config(device_id=name, display_name=f"Device {name}")
        return svc

    def test_device_flow_and_private_repo_enforcement(self) -> None:
        svc = self._new_service("deck-a", "Galileo")

        # Start Device Flow and verify pending -> authorized transition
        started = svc.start_device_auth("Ov23liTestClientId")
        self.assertTrue(started["ok"])
        self.assertEqual(started["user_code"], "ABCD-1234")

        pending = svc.poll_device_auth("Ov23liTestClientId", started["device_code"])
        self.assertEqual(pending["status"], "pending")

        self.gh_server.authorize_device_code(started["device_code"])
        authed = svc.poll_device_auth("Ov23liTestClientId", started["device_code"])
        self.assertEqual(authed["status"], "authorized")
        self.assertEqual(authed["username"], "testdeckuser")

        # Auth credentials file MUST NOT expose access_token via get_status()
        status = svc.get_status()
        self.assertTrue(status["authenticated"])
        self.assertNotIn("access_token", status)

        # Public repository must be strictly rejected!
        self.gh_server.add_repo("testdeckuser", "public-danger-vault", private=False)
        public_res = svc.setup_repository(repo_name="public-danger-vault", create_if_missing=False)
        self.assertFalse(public_res["ok"])
        self.assertIn("PUBLIC", public_res["error"])

        # Private repository creation succeeds
        priv_res = svc.setup_repository(repo_name="decky-sync-vault", create_if_missing=True)
        self.assertTrue(priv_res["ok"])
        self.assertTrue(priv_res["repo"]["private"])

    def test_scanner_skips_self_and_packager_enforces_blob_limit(self) -> None:
        svc = self._new_service("deck-a", "Galileo")
        populate_mock_deck_a(svc.paths)

        scan = svc.scan_local_plugins()
        folders = [p["folder_name"] for p in scan["plugins"]]
        self.assertEqual(
            sorted(folders),
            ["Custom-Sideload-Tool", "PowerTools", "SDH-CssLoader"],
        )
        self.assertNotIn("decky-sync", folders)

        by_folder = {p["folder_name"]: p for p in scan["plugins"]}
        self.assertEqual(by_folder["SDH-CssLoader"]["source_type"], "store")
        self.assertTrue(by_folder["SDH-CssLoader"]["requires_root"])
        self.assertFalse(by_folder["SDH-CssLoader"]["hardware_sensitive"])

        self.assertEqual(by_folder["PowerTools"]["source_type"], "store")
        self.assertTrue(by_folder["PowerTools"]["hardware_sensitive"])

        self.assertEqual(by_folder["Custom-Sideload-Tool"]["source_type"], "sideloaded")
        self.assertTrue(by_folder["Custom-Sideload-Tool"]["has_settings"])

        # Write a huge dummy settings file and verify blob size guardrail skips it cleanly
        huge_file = svc.paths.all_settings_dir / "custom-sideload-tool" / "huge_cache.bin"
        huge_file.write_bytes(b"x" * 2048)
        rescan = svc.scan_local_plugins()
        packaged = build_device_snapshot_files(
            rescan["device"],
            rescan["plugins"],
            svc.paths,
            max_blob_bytes=1024,
        )
        self.assertTrue(any(w["type"] == "blob_size_limit" for w in packaged["warnings"]))
        self.assertNotIn("devices/deck-a/plugins/Custom-Sideload-Tool/settings/huge_cache.bin", packaged["files"])
        # Verify MAX_BLOB_BYTES constant stays cleanly under 50 MB
        self.assertLess(MAX_BLOB_BYTES, 50 * 1024 * 1024)

    def test_settings_lookup_excludes_auth_and_non_folder_names(self) -> None:
        svc = self._new_service("source", "Galileo")
        svc.save_pat_auth("ghp_mock_secret")
        plugin = svc.paths.plugins_dir / "Example"
        plugin.mkdir()
        for name in ("decky-sync", "Decky Sync", "Decky_Sync", ".", "..", "../settings/decky-sync",
                     str(svc.paths.settings_dir)):
            with self.subTest(name=name):
                (plugin / "plugin.json").write_text(json.dumps({"name": name}))
                (plugin / "package.json").write_text(json.dumps({"name": name}))
                scan = svc.scan_local_plugins()
                self.assertFalse(scan["plugins"][0]["has_settings"])
                package = build_device_snapshot_files(scan["device"], scan["plugins"], svc.paths)
                self.assertFalse(any("/settings/" in path for path in package["files"]))

    def test_linked_files_are_excluded_from_zip_and_settings(self) -> None:
        svc = self._new_service("source", "Galileo")
        populate_mock_deck_a(svc.paths)
        svc.save_pat_auth("ghp_mock_secret")
        plugin = svc.paths.plugins_dir / "Custom-Sideload-Tool"
        settings = svc.paths.all_settings_dir / "custom-sideload-tool"
        try:
            (plugin / "linked").symlink_to(svc.paths.auth_path)
            (settings / "linked").symlink_to(svc.paths.auth_path)
        except OSError as exc:
            self.skipTest(f"Symbolic links unavailable: {exc}")
        scan = svc.scan_local_plugins()
        package = build_device_snapshot_files(scan["device"], scan["plugins"], svc.paths)
        prefix = "devices/source/plugins/Custom-Sideload-Tool"
        self.assertNotIn(f"{prefix}/settings/linked", package["files"])
        self.assertFalse(json.loads(package["files"][f"{prefix}/meta.json"])["settings_complete"])
        with zipfile.ZipFile(io.BytesIO(package["files"][f"{prefix}/plugin.zip"])) as archive:
            self.assertNotIn("Custom-Sideload-Tool/linked", archive.namelist())

    def test_incomplete_tree_aborts_without_writing(self) -> None:
        source, _ = self._backup_pair()
        original_api = source.github._api

        def incomplete_tree(method, path, **kwargs):
            if method == "GET" and "/git/trees/" in path:
                return {"tree": [], "truncated": True}
            self.assertEqual(method, "GET")
            return original_api(method, path, **kwargs)

        with patch.object(source.github, "_api", side_effect=incomplete_tree):
            self.assertIn("incomplete", source.push_snapshot()["error"])
            self.assertIn("incomplete", source.list_remote_devices()["error"])

    def test_empty_scan_keeps_existing_device_backup(self) -> None:
        source, _ = self._backup_pair()
        with patch.object(source, "scan_local_plugins", return_value={"plugins": []}):
            self.assertFalse(source.push_snapshot()["ok"])
        devices = source.list_remote_devices()["devices"]
        self.assertEqual(devices[0]["plugin_count"], 3)

    def test_preview_defers_settings_downloads_and_checks_selected_bytes(self) -> None:
        source, target = self._backup_pair()
        config = "SDH-CssLoader/config.json"
        sha = compute_git_blob_sha1((source.paths.all_settings_dir / config).read_bytes())
        local = target.paths.all_settings_dir / config
        original = local.read_bytes()
        with patch.object(target.github, "get_blob_bytes", wraps=target.github.get_blob_bytes) as reads:
            diff = target.compute_diff("source")
            self.assertTrue(diff["ok"])
            self.assertEqual(reads.call_count, 4)  # one device and three plugin manifests
            self.gh_server.blobs[sha] = b"incorrect contents"
            result = target.apply_pull(
                remote_device_id="source", trigger_restart=False,
                selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}],
            )
            self.assertIn("checksum mismatch", result["error"])
            self.assertEqual(reads.call_count, 5)
            self.assertEqual(reads.call_args.args[-1], sha)
        self.assertEqual(local.read_bytes(), original)
        self.assertFalse(target.paths.rollback_archive_path.exists())

    def test_preview_requires_same_private_vault(self) -> None:
        _, target = self._backup_pair()
        self.assertTrue(target.compute_diff("source")["ok"])
        options = dict(remote_device_id="source", trigger_restart=False, require_preview=True,
                       selections=[{"folder_name": "SDH-CssLoader", "install_plugin": True}])
        self.gh_server.repos["testdeckuser/decky-sync-vault"]["private"] = False
        self.assertIn("PUBLIC", target.apply_pull(**options)["error"])
        self.assertTrue(target.setup_repository(repo_name="other-vault")["ok"])
        self.assertIn("preview changed", target.apply_pull(**options)["error"])
        self.assertFalse(target.paths.rollback_archive_path.exists())

    def test_empty_import_preserves_undo(self) -> None:
        _, target = self._backup_pair()
        self.assertTrue(target.apply_pull(
            remote_device_id="source", trigger_restart=False,
            selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}],
        )["ok"])
        archive = target.paths.rollback_archive_path
        before = archive.read_bytes()
        if os.name == "posix":
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
        result = target.apply_pull(remote_device_id="source", selections=[], trigger_restart=False)
        self.assertFalse(result["ok"])
        self.assertEqual(archive.read_bytes(), before)

    def test_end_to_end_push_diff_pull_and_offline_rollback(self) -> None:
        deck_a = self._new_service("deck-a", "Galileo")
        populate_mock_deck_a(deck_a.paths)
        deck_a.save_pat_auth("ghp_mock_secret")
        deck_a.setup_repository(repo_name="decky-sync-vault", create_if_missing=True)

        push_a = deck_a.push_snapshot()
        self.assertTrue(push_a["ok"])
        self.assertEqual(push_a["included_count"], 3)

        # Device B setup & push so vault holds two isolated devices
        deck_b = self._new_service("deck-b", "Jupiter")
        populate_mock_deck_b(deck_b.paths)
        deck_b.save_pat_auth("ghp_mock_secret")
        deck_b.setup_repository(repo_name="decky-sync-vault", create_if_missing=False)
        push_b = deck_b.push_snapshot()
        self.assertTrue(push_b["ok"])
        self.assertEqual(push_b["included_count"], 2)

        # Removing a plugin on Device A and pushing must prune stale tree blobs on A without touching B
        import shutil

        shutil.rmtree(deck_a.paths.plugins_dir / "PowerTools")
        push_a_2 = deck_a.push_snapshot()
        self.assertTrue(push_a_2["ok"])
        self.assertGreater(push_a_2["reused_blobs"], 0)
        self.assertNotIn("PowerTools", [p["folder_name"] for p in deck_b.compute_diff("deck-a")["items"]])
        devices_res = deck_b.list_remote_devices()
        self.assertEqual({d["device_id"] for d in devices_res["devices"]}, {"deck-a", "deck-b"})

        # Restore PowerTools on A and re-push so full diff case (including hw_sensitive) is exercised
        populate_mock_deck_a(deck_a.paths)
        self.assertTrue(deck_a.push_snapshot()["ok"])

        # Compute diff on Device B (Jupiter) pulling from Device A (Galileo)
        diff = deck_b.compute_diff("deck-a")
        self.assertTrue(diff["ok"])
        self.assertTrue(diff["hardware_mismatch"])
        items = {item["folder_name"]: item for item in diff["items"]}

        # CSS Loader differs in both version & settings
        self.assertEqual(items["SDH-CssLoader"]["status"], "version_mismatch")
        self.assertTrue(items["SDH-CssLoader"]["default_install_plugin"])
        self.assertTrue(items["SDH-CssLoader"]["default_import_settings"])

        # PowerTools missing on B, but hardware_mismatch causes hardware_warning + unchecked defaults!
        self.assertEqual(items["PowerTools"]["status"], "missing_locally")
        self.assertTrue(items["PowerTools"]["hardware_warning"])
        self.assertFalse(items["PowerTools"]["default_install_plugin"])
        self.assertFalse(items["PowerTools"]["default_import_settings"])

        # Sideloaded plugin missing on B -> checked by default
        self.assertEqual(items["Custom-Sideload-Tool"]["status"], "missing_locally")
        self.assertTrue(items["Custom-Sideload-Tool"]["default_install_plugin"])
        self.assertTrue(items["Custom-Sideload-Tool"]["default_import_settings"])

        # Local-Only Helper untouched by default
        self.assertEqual(items["Local-Only-Helper"]["status"], "local_only")
        self.assertFalse(items["Local-Only-Helper"]["default_uninstall_local"])

        # Apply default selections onto Device B (without systemd restart)
        selections = [
            {
                "folder_name": item["folder_name"],
                "install_plugin": item["default_install_plugin"],
                "import_settings": item["default_import_settings"],
                "uninstall_local": item["default_uninstall_local"],
            }
            for item in diff["items"]
        ]
        pull_res = deck_b.apply_pull(
            remote_device_id="deck-a",
            selections=selections,
            trigger_restart=False,
        )
        self.assertTrue(pull_res["ok"])
        self.assertTrue(deck_b.get_status()["rollback_available"])
        self.assertIsNotNone(deck_b.get_status()["pending_receipt"])

        # Verify Device B now has CSS Loader v2.1.3, CleanDeck theme, Custom-Sideload-Tool, and kept Local-Only-Helper
        css_pkg = json.loads((deck_b.paths.plugins_dir / "SDH-CssLoader" / "package.json").read_text())
        self.assertEqual(css_pkg["version"], "2.1.3")
        css_cfg = json.loads((deck_b.paths.all_settings_dir / "SDH-CssLoader" / "config.json").read_text())
        self.assertEqual(css_cfg["theme"], "CleanDeck")
        self.assertTrue((deck_b.paths.plugins_dir / "Custom-Sideload-Tool" / "main.py").is_file())
        self.assertFalse((deck_b.paths.plugins_dir / "PowerTools").exists())
        self.assertTrue((deck_b.paths.plugins_dir / "Local-Only-Helper").exists())

        # Acknowledge receipt clears pending_receipt
        deck_b.acknowledge_pull_receipt()
        self.assertIsNone(deck_b.get_status()["pending_receipt"])

        # Offline Rollback restores Device B back to v2.0.0 and ClassicLCD and removes newly added Custom-Sideload-Tool
        undo = deck_b.undo_last_pull(trigger_restart=False)
        self.assertTrue(undo["ok"])
        css_pkg_after = json.loads((deck_b.paths.plugins_dir / "SDH-CssLoader" / "package.json").read_text())
        self.assertEqual(css_pkg_after["version"], "2.0.0")
        css_cfg_after = json.loads((deck_b.paths.all_settings_dir / "SDH-CssLoader" / "config.json").read_text())
        self.assertEqual(css_cfg_after["theme"], "ClassicLCD")
        self.assertFalse((deck_b.paths.plugins_dir / "Custom-Sideload-Tool").exists())

    def test_apply_failure_restores_already_removed_plugins(self) -> None:
        deck_a = self._new_service("deck-a", "Galileo")
        populate_mock_deck_a(deck_a.paths)
        self.assertTrue(deck_a.quick_connect_pat("ghp_mock_secret")["ok"])
        self.assertTrue(deck_a.push_snapshot()["ok"])

        deck_b = self._new_service("deck-b", "Jupiter")
        populate_mock_deck_b(deck_b.paths)
        self.assertTrue(deck_b.quick_connect_pat("ghp_mock_secret")["ok"])
        css_package = deck_b.paths.plugins_dir / "SDH-CssLoader" / "package.json"
        local_plugin = deck_b.paths.plugins_dir / "Local-Only-Helper" / "plugin.json"
        original_package = css_package.read_bytes()
        original_local_plugin = local_plugin.read_bytes()

        with patch("py_modules.installer.shutil.move", side_effect=OSError("move failed")):
            result = deck_b.apply_pull(
                remote_device_id="deck-a",
                selections=[
                    {"folder_name": "Local-Only-Helper", "uninstall_local": True},
                    {"folder_name": "SDH-CssLoader", "install_plugin": True},
                ],
                trigger_restart=False,
            )

        self.assertFalse(result["ok"])
        self.assertIn("Restored the pre-pull files", result["error"])
        self.assertEqual(css_package.read_bytes(), original_package)
        self.assertEqual(local_plugin.read_bytes(), original_local_plugin)
        self.assertIsNone(deck_b.get_status()["pending_receipt"])

    def test_incomplete_and_legacy_settings_preserve_local_files(self) -> None:
        deck_a = self._new_service("deck-a", "Galileo")
        populate_mock_deck_a(deck_a.paths)
        self.assertTrue(deck_a.quick_connect_pat("ghp_mock_secret")["ok"])
        settings_a = deck_a.paths.all_settings_dir / "SDH-CssLoader"
        (settings_a / "oversized.bin").write_bytes(b"x" * 2048)
        scan = deck_a.scan_local_plugins()
        pkg = build_device_snapshot_files(
            scan["device"], scan["plugins"], deck_a.paths, max_blob_bytes=1024,
        )
        self.assertTrue(pkg["warnings"])

        deck_b = self._new_service("deck-b", "Jupiter")
        populate_mock_deck_b(deck_b.paths)
        self.assertTrue(deck_b.quick_connect_pat("ghp_mock_secret")["ok"])
        settings_b = deck_b.paths.all_settings_dir / "SDH-CssLoader"
        omitted = settings_b / "oversized.bin"
        omitted.write_bytes(b"local contents")
        meta_path = "devices/deck-a/plugins/SDH-CssLoader/meta.json"

        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                if legacy:
                    meta = json.loads(pkg["files"][meta_path])
                    self.assertFalse(meta.pop("settings_complete"))
                    pkg["files"][meta_path] = json.dumps(meta).encode()
                deck_a.github.push_device_snapshot(
                    token="ghp_mock_secret", owner="testdeckuser", repo="decky-sync-vault",
                    branch="main", device_id="deck-a", snapshot_files=pkg["files"],
                )
                self.assertTrue(deck_b.compute_diff("deck-a")["ok"])
                result = deck_b.apply_pull(
                    remote_device_id="deck-a",
                    selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}],
                    trigger_restart=False,
                )
                self.assertTrue(result["ok"], result)
                self.assertEqual(omitted.read_bytes(), b"local contents")
                self.assertEqual((settings_b / "config.json").read_bytes(), (settings_a / "config.json").read_bytes())
                self.assertTrue(deck_b.undo_last_pull(trigger_restart=False)["ok"])

    def test_sha256_mismatch_aborts_before_mutating_decky_home(self) -> None:
        deck_a = self._new_service("deck-a", "Galileo")
        populate_mock_deck_a(deck_a.paths)
        deck_a.save_pat_auth("ghp_mock_secret")
        deck_a.setup_repository(repo_name="decky-sync-vault", create_if_missing=True)
        deck_a.push_snapshot()

        deck_b = self._new_service("deck-b", "Jupiter")
        populate_mock_deck_b(deck_b.paths)
        deck_b.save_pat_auth("ghp_mock_secret")
        deck_b.setup_repository(repo_name="decky-sync-vault", create_if_missing=False)

        # Corrupt downloaded Store artifact bytes
        bad_url = next(iter(self.artifacts.keys()))
        self.artifacts[bad_url] = b"corrupted-zip-payload"

        res = deck_b.apply_pull(
            remote_device_id="deck-a",
            selections=[
                {
                    "folder_name": "SDH-CssLoader",
                    "install_plugin": True,
                    "import_settings": True,
                    "uninstall_local": False,
                }
            ],
            trigger_restart=False,
        )
        self.assertFalse(res["ok"])
        self.assertIn("SHA-256 mismatch", res["error"])

        # Existing v2.0.0 on Device B must remain completely untouched
        css_pkg = json.loads((deck_b.paths.plugins_dir / "SDH-CssLoader" / "package.json").read_text())
        self.assertEqual(css_pkg["version"], "2.0.0")

    def test_store_install_checks_url_hash_and_root_declaration(self) -> None:
        target = self._new_service("target", "Galileo")
        version = self.catalog[0]["versions"][0]
        item = {"folder_name": "SDH-CssLoader", "source_type": "store"}
        for url, digest, error in (
            ("http://example.org/plugin.zip", version["hash"], "HTTPS"),
            (version["artifact"], "", "SHA-256"),
            (version["artifact"], version["hash"], "root access"),
        ):
            with self.subTest(url=url, digest=digest):
                item.update(download_url=url, sha256=digest)
                with self.assertRaisesRegex(InstallError, error):
                    apply_pull_plan(
                        paths=target.paths, remote_snapshot={"plugins": [item]},
                        selections=[{"folder_name": "SDH-CssLoader", "install_plugin": True}],
                        download_fn=self.download_fn, trigger_restart=False,
                    )
                self.assertFalse(target.paths.rollback_archive_path.exists())

    def test_zip_slip_blocked(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../evil.txt", b"pwned")
        with self.assertRaises(InstallError):
            safe_extract_zip(buf.getvalue(), self.tmp_path / "out" / "Plugin", "Plugin")

    def test_quick_connect_pat_and_file_import(self) -> None:
        svc = self._new_service("deck-quick", "Galileo")

        # Reject public repo atomically without saving credentials
        self.gh_server.add_repo("testdeckuser", "public-vault", private=False)
        bad_res = svc.quick_connect_pat("ghp_mock_secret", repo_name="public-vault")
        self.assertFalse(bad_res["ok"])
        self.assertIn("PUBLIC", bad_res["error"])
        self.assertFalse(svc.get_status()["authenticated"])

        # Token file auto-import from ~/Downloads/decky-sync-token.txt creates private vault in one shot
        downloads = svc.paths.user_home / "Downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        (downloads / "decky-sync-token.txt").write_text("# comment line\nghp_mock_secret\n", encoding="utf-8")

        imp_res = svc.import_token_from_file()
        self.assertTrue(imp_res["ok"])
        self.assertEqual(imp_res["username"], "testdeckuser")
        status = svc.get_status()
        self.assertTrue(status["authenticated"])
        self.assertTrue(status["repo_configured"])
        self.assertEqual(status["repo_name"], "decky-sync-vault")

    def test_build_ssl_context_strict_verification(self) -> None:
        import ssl
        from py_modules.config import build_ssl_context

        ctx = build_ssl_context()
        self.assertIsInstance(ctx, ssl.SSLContext)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def test_legacy_master_folder_is_ignored_and_preserved(self) -> None:
        deck_a = self._new_service("deck-a", "Galileo")
        populate_mock_deck_a(deck_a.paths)
        deck_a.save_pat_auth("ghp_mock_secret")
        deck_a.setup_repository(repo_name="decky-sync-vault", create_if_missing=True)

        # Seed a legacy master/ folder in the mock vault
        gh = self.gh_server.client()
        push_initial = deck_a.push_snapshot()
        self.assertTrue(push_initial["ok"])
        head_sha, tree_sha = gh.get_branch_head("ghp_mock_secret", "testdeckuser", "decky-sync-vault", "main")
        gh._commit_tree_updates(
            token="ghp_mock_secret",
            owner="testdeckuser",
            repo="decky-sync-vault",
            branch="main",
            head_commit_sha=head_sha,
            existing_blobs={},
            base_tree=tree_sha,
            desired_files={"master/master.json": b'{"revision": 1}\n'},
            commit_message="Legacy master",
        )

        # Device B pushes its own folder; list_remote_devices ignores master/ and preserves it
        deck_b = self._new_service("deck-b", "Jupiter")
        populate_mock_deck_b(deck_b.paths)
        deck_b.save_pat_auth("ghp_mock_secret")
        deck_b.setup_repository(repo_name="decky-sync-vault", create_if_missing=False)
        push_b = deck_b.push_snapshot()
        self.assertTrue(push_b["ok"])

        listed = deck_b.list_remote_devices()
        self.assertTrue(listed["ok"])
        self.assertEqual({d["device_id"] for d in listed["devices"]}, {"deck-a", "deck-b"})

        _, final_tree_sha = gh.get_branch_head("ghp_mock_secret", "testdeckuser", "decky-sync-vault", "main")
        final_paths = {
            item["path"]
            for item in gh.get_recursive_tree("ghp_mock_secret", "testdeckuser", "decky-sync-vault", final_tree_sha)
            if item.get("type") == "blob"
        }
        self.assertIn("master/master.json", final_paths)
        self.assertIn("README.md", final_paths)
        self.assertIn("devices/deck-a/plugins/PowerTools/meta.json", final_paths)


if __name__ == "__main__":
    unittest.main()
