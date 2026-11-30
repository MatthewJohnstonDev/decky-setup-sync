from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import DeckySyncService
from py_modules.config import MAX_BLOB_BYTES
from py_modules.installer import InstallError, safe_extract_zip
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

    def test_zip_slip_blocked(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../evil.txt", b"pwned")
        with self.assertRaises(InstallError):
            safe_extract_zip(buf.getvalue(), self.tmp_path / "out" / "Plugin", "Plugin")


if __name__ == "__main__":
    unittest.main()
