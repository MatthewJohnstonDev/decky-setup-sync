from __future__ import annotations

import errno
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import DeckySyncService
from py_modules import config as config_module
from py_modules import installer
from py_modules.config import MAX_BLOB_BYTES
from py_modules.github_client import compute_git_blob_sha1
from py_modules.installer import (
    InstallError,
    apply_pull_plan,
    create_rollback_snapshot,
    restore_rollback_snapshot,
    safe_extract_zip,
)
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

    @patch("py_modules.config.socket.gethostname", return_value="steamdeck")
    def test_same_model_default_devices_keep_separate_backups(self, _hostname) -> None:
        devices = {}
        for name, populate, count in (("a", populate_mock_deck_a, 3), ("b", populate_mock_deck_b, 2)):
            paths = create_mock_deck_paths(self.tmp_path / name)
            service = DeckySyncService(paths=paths, github_client=self.gh_server.client(),
                                       store_opener=self.store_opener, hardware_product="Jupiter")
            populate(paths)
            device_id = service.get_status()["device_id"]
            self.assertEqual(DeckySyncService(paths=paths, hardware_product="Jupiter").get_status()["device_id"],
                             device_id)
            self.assertTrue(service.quick_connect_pat("ghp_mock_secret")["ok"])
            self.assertTrue(service.push_snapshot()["ok"])
            self.assertNotIn(device_id, devices)
            devices[device_id] = count
        listed = service.list_remote_devices()["devices"]
        self.assertEqual({d["device_id"]: d["plugin_count"] for d in listed}, devices)
        for saved_id in ("steam-deck-lcd", "my-deck"):
            service.update_device_config(device_id=saved_id)
            self.assertEqual(DeckySyncService(paths=paths).get_status()["device_id"], saved_id)

    def _heroic_pair(self):
        source, target = self._backup_pair()
        slug = "decky-heroic-integration"
        for device in (source, target):
            plugin = device.paths.plugins_dir / slug
            plugin.mkdir()
            (plugin / "plugin.json").write_text(json.dumps({"name": "Heroic Integration"}))
            settings = device.paths.all_settings_dir / slug
            settings.mkdir()
            for name in ("heroic_integration.db", "heroic_integration.db-wal", "downloads.json"):
                (settings / name).write_bytes(b"private local data")
        data = {
            "matches": {"format": slug + ".matches", "version": 1, "games": {
                "gog:1": {"match": "manual", "steamAppId": 22, "allowSync": True, "shortcutId": 111,
                          "managedByPlugin": True, "token": "secret"},
                "nile:2": {"match": "manual_unmatched", "skipSync": True},
                "legendary:A": {"match": "auto", "steamAppId": 33}}},
            "collections": {"format": slug + ".collections", "version": 1,
                            "collections": [{"id": "a", "name": "RPG"}],
                            "games": {"gog:1": {"collections": ["a"], "hidden": True, "favorite": True}}},
        }
        self.assertTrue(source.push_snapshot([], data)["ok"])
        self.assertTrue(source.get_status()["include_heroic"])
        return source, target, slug, data

    def test_heroic_selective_round_trip_pending_queue_and_undo(self):
        source, target, slug, data = self._heroic_pair()
        self.assertFalse(source.push_snapshot()["ok"])  # unavailable provider must not erase the export
        for value in self.gh_server.blobs.values():
            self.assertNotIn(b"private local data", value)
            self.assertNotIn(b"managedByPlugin", value)
            self.assertNotIn(b"shortcutId", value)
            self.assertNotIn(b'"secret"', value)
        diff = target.compute_diff("source", data)
        item = next(i for i in diff["items"] if i["folder_name"] == slug)
        self.assertEqual(item["status"], "identical")
        self.assertEqual(item["portable_defaults"], [])
        diff = target.compute_diff("source")
        item = next(i for i in diff["items"] if i["folder_name"] == slug)
        self.assertEqual(item["status"], "settings_differ")
        self.assertFalse(item["has_remote_settings"])
        self.assertEqual(item["portable_counts"], {"manual": 1, "auto": 1, "manual_unmatched": 1,
                         "preferences": 2, "collections": 1, "favorite": 1, "hidden": 1})
        self.assertNotIn("hidden", item["portable_defaults"])
        inbox = target.paths.all_settings_dir / ".decky-sync-heroic"
        inbox.mkdir()
        (inbox / "previous").write_bytes(b"pending")
        selected = ["manual", "favorite"]
        result = target.apply_pull(remote_device_id="source", trigger_restart=False, require_preview=True,
                                   selections=[{"folder_name": slug, "portable": selected}])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["receipt"]["heroic_choices"], selected)
        matches = json.loads(next(inbox.glob("matches-*.json")).read_bytes())
        self.assertEqual(matches["games"], {"gog:1": {"match": "manual", "steamAppId": 22}})
        collections = json.loads(next(inbox.glob("collections-*.json")).read_bytes())
        self.assertEqual(collections["games"], {"gog:1": {"collections": [], "favorite": True}})
        self.assertEqual(collections["collections"], [])
        self.assertTrue((inbox / "previous").exists())
        self.assertEqual((target.paths.all_settings_dir / slug / "downloads.json").read_bytes(), b"private local data")
        self.assertTrue(target.undo_last_pull(trigger_restart=False)["ok"])
        self.assertEqual(list(inbox.iterdir()), [inbox / "previous"])

    def test_heroic_rejects_corruption_legacy_settings_and_inbox_aliases(self):
        source, target, slug, data = self._heroic_pair()
        for sha, value in self.gh_server.blobs.items():
            if b'decky-heroic-integration.matches' in value:
                self.gh_server.blobs[sha] = b"corrupt"
        self.assertIn("checksum", target.compute_diff("source")["error"])
        self.assertFalse(target.paths.rollback_archive_path.exists())
        data["matches"]["version"] = 2
        self.assertFalse(source.push_snapshot([], data)["ok"])
        self.assertTrue(source.push_snapshot([], None)["ok"])
        preview = target.compute_diff("source")
        self.assertTrue(preview["ok"])
        for folder in (slug, "Heroic Integration", ".decky-sync-heroic"):
            remote = {"plugins": [{"folder_name": "other", "settings_folder": folder,
                                    "settings_blobs": {"downloads.json": "bad"}}]}
            with self.assertRaisesRegex(InstallError, "device-specific"):
                apply_pull_plan(paths=target.paths, remote_snapshot=remote, trigger_restart=False,
                                selections=[{"folder_name": "other", "import_settings": True}])
        self.assertFalse(target.paths.rollback_archive_path.exists())

    def test_legacy_heroic_preview_never_downloads_raw_settings(self):
        _, target = self._backup_pair()
        prefix = "devices/old/plugins/"
        slug = "decky-heroic-integration"
        tree = [{"path": prefix + slug + "/settings/heroic_integration.db", "type": "blob", "sha": "old"}]
        with patch.object(target.github, "get_blob_bytes") as download:
            items = target.github._parse_plugins_tree(token="mock", owner="owner", repo="repo",
                                                      tree=tree, plugins_prefix=prefix)
        download.assert_not_called()
        self.assertTrue(items[0]["heroic"])
        self.assertFalse(items[0]["has_settings"])
        self.assertFalse(items[0]["settings_blobs"])

    def test_heroic_linked_inbox_fails_before_any_plugin_install(self):
        _, target, slug, _ = self._heroic_pair()
        (target.paths.all_settings_dir / ".decky-sync-heroic").symlink_to(target.paths.settings_dir)
        result = target.apply_pull(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": "Custom-Sideload-Tool", "install_plugin": True},
            {"folder_name": slug, "portable": ["manual"]}])
        self.assertFalse(result["ok"])
        self.assertFalse((target.paths.plugins_dir / "Custom-Sideload-Tool").exists())
        self.assertFalse(target.paths.rollback_archive_path.exists())

    def test_import_and_undo_protect_plugin_metadata(self) -> None:
        _, target = self._backup_pair()
        with patch("py_modules.installer._resolve_decky_user_ids", return_value=(1000, 1000)), \
                patch("py_modules.installer.os.chown") as chown:
            result = target.apply_pull(
                remote_device_id="source", trigger_restart=False, selections=[
                    {"folder_name": "Custom-Sideload-Tool", "install_plugin": True, "import_settings": True},
                    {"folder_name": "Local-Only-Helper", "uninstall_local": True},
                    {"folder_name": "SDH-CssLoader", "install_plugin": True},
                ])
            self.assertTrue(result["ok"], result)
            self.assertTrue(target.undo_last_pull(trigger_restart=False)["ok"])
        owners = {}
        for call in chown.call_args_list:
            path, uid, gid = call.args
            self.assertFalse(call.kwargs.get("follow_symlinks", True))
            owners[tuple(Path(path).parts[-2:])] = (uid, gid)
        for folder in ("Custom-Sideload-Tool", "Local-Only-Helper"):
            self.assertEqual(owners[("plugins", folder)], (0, 0))
            self.assertEqual(owners[(folder, "plugin.json")], (0, 0))
            self.assertEqual(owners[(folder, "package.json")], (1000, 1000))
        self.assertEqual(owners[("SDH-CssLoader", "package.json")], (0, 0))
        self.assertEqual(owners[("custom-sideload-tool", "settings.json")], (1000, 1000))
        restored = target.paths.plugins_dir / "Local-Only-Helper"
        for path in (restored, restored / "plugin.json"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o755)

    def test_undo_ignores_legacy_and_replaced_archives(self) -> None:
        _, target = self._backup_pair()
        legacy = target.paths.runtime_dir / "local-rollback.tar.gz"
        legacy.write_bytes(b"untrusted")
        self.assertFalse(target.get_status()["rollback_available"])
        self.assertFalse(target.undo_last_pull(trigger_restart=False)["ok"])
        result = target.apply_pull(remote_device_id="source", trigger_restart=False,
                                   selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}])
        self.assertTrue(result["ok"], result)
        archive = target.paths.rollback_archive_path
        self.assertEqual(archive.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(legacy.read_bytes(), b"untrusted")
        archive.chmod(0o644)
        self.assertFalse(target.get_status()["rollback_available"])
        self.assertFalse(target.undo_last_pull(trigger_restart=False)["ok"])
        archive.unlink()
        archive.symlink_to(legacy)
        self.assertFalse(target.get_status()["rollback_available"])
        self.assertFalse(target.undo_last_pull(trigger_restart=False)["ok"])

    def test_incomplete_plugin_folder_survives_undo_and_automatic_rollback(self) -> None:
        _, target = self._backup_pair()
        partial = target.paths.plugins_dir / "Custom-Sideload-Tool"
        partial.mkdir()
        (partial / "unfinished").write_bytes(b"local")
        other = target.paths.plugins_dir / "Local-Only-Helper" / "plugin.json"
        original = other.read_bytes()
        options = dict(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": partial.name, "install_plugin": True},
            {"folder_name": other.parent.name, "uninstall_local": True},
        ])
        with patch("py_modules.installer._resolve_decky_user_ids", return_value=(1000, 1000)), \
                patch("py_modules.installer.os.chown"):
            for fail in (False, True):
                with self.subTest(fail=fail):
                    if fail:
                        with patch("py_modules.installer.atomic_write_json", side_effect=OSError("receipt failed")):
                            self.assertIn("Restored the pre-pull files", target.apply_pull(**options)["error"])
                    else:
                        self.assertTrue(target.apply_pull(**options)["ok"])
                        self.assertTrue((partial / "plugin.json").is_file())
                        result = target.undo_last_pull(trigger_restart=False)
                        self.assertTrue(result["ok"], result)
                    self.assertEqual((partial / "unfinished").read_bytes(), b"local")
                    self.assertFalse((partial / "plugin.json").exists())
                    self.assertEqual(partial.stat().st_mode & 0o777, 0o755)
                    self.assertEqual(other.read_bytes(), original)

    def test_different_mounts_block_import_and_undo_before_any_changes(self) -> None:
        _, target = self._backup_pair()
        local = target.paths.all_settings_dir / "SDH-CssLoader" / "config.json"
        other = target.paths.plugins_dir / "Local-Only-Helper" / "plugin.json"
        original = local.read_bytes()
        options = dict(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": "SDH-CssLoader", "import_settings": True},
            {"folder_name": "Local-Only-Helper", "uninstall_local": True},
        ])
        with patch("py_modules.installer._mount_id", side_effect=[1, 2]):
            self.assertIn("same mount", target.apply_pull(**options)["error"])
        self.assertEqual(local.read_bytes(), original)
        self.assertTrue(other.is_file())
        self.assertFalse(target.paths.rollback_archive_path.exists())
        self.assertTrue(target.apply_pull(**options)["ok"])
        imported = local.read_bytes()
        with patch("py_modules.installer._mount_id", side_effect=[1, 2]):
            self.assertIn("same mount", target.undo_last_pull(trigger_restart=False)["error"])
        self.assertEqual(local.read_bytes(), imported)
        self.assertFalse(other.exists())

    def test_failed_settings_swap_keeps_live_directory_on_import_and_undo(self) -> None:
        _, target = self._backup_pair()
        local = target.paths.all_settings_dir / "SDH-CssLoader" / "config.json"
        first = target.paths.all_settings_dir / "custom-sideload-tool" / "settings.json"
        options = dict(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": "Custom-Sideload-Tool", "import_settings": True},
            {"folder_name": "SDH-CssLoader", "import_settings": True},
        ])
        for undo in (False, True):
            with self.subTest(undo=undo):
                if undo:
                    self.assertTrue(target.apply_pull(**options)["ok"])
                else:
                    self.assertFalse(first.parent.exists())
                original = local.read_bytes()
                inode = local.parent.stat().st_ino
                with patch("py_modules.installer._exchange_directories",
                           side_effect=OSError(errno.EXDEV, "cross-device rename")):
                    result = target.undo_last_pull(trigger_restart=False) if undo else target.apply_pull(**options)
                self.assertIn("cross-device rename", result["error"])
                self.assertNotIn("Automatic rollback failed", result["error"])
                self.assertEqual(local.read_bytes(), original)
                self.assertEqual(local.parent.stat().st_ino, inode)
                if not undo:
                    self.assertIn("Restored the pre-pull files", result["error"])
                    self.assertFalse(first.parent.exists())

    def test_full_disk_reverses_import_without_unpacking_snapshot(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        local = paths.all_settings_dir / "SDH-CssLoader" / "config.json"
        plugin = paths.plugins_dir / "SDH-CssLoader" / "package.json"
        removed = paths.plugins_dir / "Local-Only-Helper" / "plugin.json"
        originals = [(path, path.read_bytes(), path.parent.stat().st_ino) for path in (local, plugin, removed)]
        full = OSError(errno.ENOSPC, "No space left on device")
        with patch("py_modules.installer.atomic_write_json", side_effect=full) as receipt, \
                patch.object(tarfile.TarFile, "extractall", side_effect=full) as extract:
            result = target.apply_pull(remote_device_id="source", trigger_restart=False, selections=[
                {"folder_name": "SDH-CssLoader", "install_plugin": True, "import_settings": True},
                {"folder_name": "Custom-Sideload-Tool", "install_plugin": True, "import_settings": True},
                {"folder_name": "Local-Only-Helper", "uninstall_local": True},
            ])
        receipt.assert_called_once()
        self.assertIn("No space left", result["error"])
        self.assertIn("Restored the pre-pull files", result["error"])
        extract.assert_not_called()
        for path, contents, inode in originals:
            self.assertEqual(path.read_bytes(), contents)
            self.assertEqual(path.parent.stat().st_ino, inode)
        self.assertFalse((paths.plugins_dir / "Custom-Sideload-Tool").exists())
        self.assertFalse((paths.all_settings_dir / "custom-sideload-tool").exists())
        self.assertTrue(paths.rollback_available())
        self.assertFalse(paths.receipt_path.exists())

    def test_failed_import_rollback_keeps_settings_saved_after_snapshot(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        exchange = installer._exchange_directories

        def save_then_swap(staged: Path, live: Path) -> None:
            if (staged / "late.json").exists():
                raise OSError(errno.ENOSPC, "rollback swap failed")
            # A running plugin saves after the snapshot, just before the import swap.
            (live / "late.json").write_bytes(b"new settings")
            exchange(staged, live)

        with patch.object(installer, "_exchange_directories", side_effect=save_then_swap), \
                patch.object(installer, "atomic_write_json", side_effect=OSError(errno.ENOSPC, "receipt failed")):
            result = target.apply_pull(remote_device_id="source", trigger_restart=False, selections=[
                {"folder_name": "SDH-CssLoader", "import_settings": True},
            ])

        self.assertIn("receipt failed", result["error"])
        self.assertIn("rollback swap failed", result["error"])
        self.assertTrue(paths.rollback_available())
        with tarfile.open(paths.rollback_archive_path) as archive:
            self.assertNotIn("settings/SDH-CssLoader/late.json", archive.getnames())
        copies = list(paths.rollback_archive_path.parent.glob("*/settings/SDH-CssLoader/late.json"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b"new settings")
        recovery = copies[0].parents[2]
        self.assertEqual(recovery.stat().st_mode & 0o777, 0o700)
        self.assertIn(str(recovery), result["error"])

    def test_staging_cleanup_failure_preserves_import_and_undo_results(self) -> None:
        source, target = self._backup_pair()
        relative = "SDH-CssLoader/config.json"
        local = target.paths.all_settings_dir / relative
        original = local.read_bytes()
        imported = (source.paths.all_settings_dir / relative).read_bytes()
        rmdir = os.rmdir

        def busy_staging(path, *args, **kwargs):
            if Path(path).name == "SDH-CssLoader":
                raise OSError(errno.ENOTEMPTY, "Directory not empty")
            return rmdir(path, *args, **kwargs)

        with patch("os.rmdir", side_effect=busy_staging), \
                patch("py_modules.installer.decky", create=True) as decky, \
                patch("py_modules.installer.trigger_detached_decky_restart", return_value=True) as restart_pull, \
                patch("main.trigger_detached_decky_restart", return_value=True) as restart_undo:
            for action, expected in (("pull", imported), ("rollback", original)):
                with self.subTest(action=action):
                    if action == "pull":
                        result = target.apply_pull(remote_device_id="source", selections=[
                            {"folder_name": "SDH-CssLoader", "import_settings": True},
                        ])
                    else:
                        result = target.undo_last_pull()
                    self.assertTrue(result["ok"], result)
                    self.assertTrue(result["restart_scheduled"])
                    self.assertEqual(local.read_bytes(), expected)
                    self.assertEqual(target.get_status()["pending_receipt"]["action"], action)
                    decky.logger.warning.assert_called_once()
                    decky.logger.warning.reset_mock()
            restart_pull.assert_called_once()
            restart_undo.assert_called_once()

    def test_unsafe_import_workspace_fails_before_any_changes(self) -> None:
        _, target = self._backup_pair()
        private = target.paths.rollback_archive_path.parent
        settings = target.paths.all_settings_dir / "SDH-CssLoader" / "config.json"
        before = settings.read_bytes()
        options = dict(remote_device_id="source", trigger_restart=False,
                       selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}])
        private.symlink_to(target.paths.runtime_dir)
        self.assertFalse(target.apply_pull(**options)["ok"])
        private.unlink()
        private.mkdir()
        private.chmod(0o755)
        self.assertFalse(target.apply_pull(**options)["ok"])
        self.assertFalse(target.paths.rollback_archive_path.exists())
        self.assertEqual(settings.read_bytes(), before)

    def test_incomplete_settings_never_write_through_local_links(self) -> None:
        source, target = self._backup_pair()
        (source.paths.all_settings_dir / "SDH-CssLoader" / "omitted").symlink_to("missing")
        self.assertTrue(source.push_snapshot()["ok"])
        local = target.paths.all_settings_dir / "SDH-CssLoader"
        (local / "config.json").rename(local / "other.json")
        (local / "config.json").symlink_to("other.json")
        before = (local / "other.json").read_bytes()
        result = target.apply_pull(remote_device_id="source", trigger_restart=False,
                                   selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}])
        self.assertIn("linked settings path", result["error"])
        self.assertEqual((local / "other.json").read_bytes(), before)
        self.assertFalse(target.paths.rollback_archive_path.exists())

    def test_rollback_rejects_unlisted_members_before_removing_files(self) -> None:
        _, target = self._backup_pair()
        local = target.paths.all_settings_dir / "SDH-CssLoader" / "config.json"
        (local.parent / "link").symlink_to(self.tmp_path)
        result = target.apply_pull(remote_device_id="source", trigger_restart=False,
                                   selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}])
        self.assertTrue(result["ok"], result)
        imported = local.read_bytes()
        archive = target.paths.rollback_archive_path
        original = archive.read_bytes()
        for name in ("plugins/unlisted/plugin.json", "settings/decky-sync/other",
                     "settings/SDH-CssLoader/../other", "settings/SDH-CssLoader/config.json",
                     "settings/SDH-CssLoader/link/through-link"):
            with self.subTest(name=name):
                with tarfile.open(fileobj=io.BytesIO(original), mode="r:gz") as src, \
                        tarfile.open(archive, "w:gz") as dst:
                    for member in src:
                        dst.addfile(member, src.extractfile(member) if member.isfile() else None)
                    dst.addfile(tarfile.TarInfo(name))
                self.assertFalse(target.undo_last_pull(trigger_restart=False)["ok"])
                self.assertEqual(local.read_bytes(), imported)
                self.assertFalse((self.tmp_path / "through-link").exists())

    def test_local_settings_links_survive_undo_and_automatic_rollback(self) -> None:
        _, target = self._backup_pair()
        settings = target.paths.all_settings_dir / "SDH-CssLoader"
        original = (settings / "config.json").read_bytes()
        outside = self.tmp_path / "external"
        outside.write_bytes(b"unchanged")
        (settings / "venv/bin").mkdir(parents=True)
        links = {"venv/bin/python": str(outside), "venv/bin/python3": "python", "venv/lib64": "lib"}
        for name, dest in links.items():
            (settings / name).symlink_to(dest)
        options = dict(remote_device_id="source", trigger_restart=False,
                       selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}])
        for fail in (False, True):
            with self.subTest(fail=fail):
                if fail:
                    with patch("py_modules.installer.atomic_write_json", side_effect=OSError("receipt failed")):
                        self.assertIn("Restored the pre-pull files", target.apply_pull(**options)["error"])
                else:
                    result = target.apply_pull(**options)
                    self.assertTrue(result["ok"], result)
                    self.assertNotEqual((settings / "config.json").read_bytes(), original)
                    self.assertTrue(target.undo_last_pull(trigger_restart=False)["ok"])
                self.assertEqual((settings / "config.json").read_bytes(), original)
                self.assertEqual(outside.read_bytes(), b"unchanged")
                for name, dest in links.items():
                    self.assertEqual(os.readlink(settings / name), dest)

    def test_first_run_device_id_write_never_drops_a_concurrent_save(self) -> None:
        paths = create_mock_deck_paths(self.tmp_path / "fresh")
        service = DeckySyncService(paths=paths, hardware_product="Jupiter")
        real_write = config_module.atomic_write_json
        first_write = threading.Event()
        saved = threading.Event()

        def slow_first_write(path, data, **kwargs):
            if not first_write.is_set():
                first_write.set()
                saved.wait(0.5)  # Without the lock, save_config finishes here.
            real_write(path, data, **kwargs)

        with patch("py_modules.config.atomic_write_json", side_effect=slow_first_write):
            status = threading.Thread(target=service.get_status)
            status.start()
            self.assertTrue(first_write.wait(5))

            def link_repo() -> None:
                service.config.save_config({"repo_owner": "someone", "repo_private_verified": True})
                saved.set()

            linker = threading.Thread(target=link_repo)
            linker.start()
            status.join(5)
            linker.join(5)
        stored = json.loads(paths.config_path.read_text())
        self.assertEqual(stored["repo_owner"], "someone")
        self.assertTrue(stored["repo_private_verified"])
        self.assertTrue(stored["device_id"])

        other = DeckySyncService(paths=create_mock_deck_paths(self.tmp_path / "readonly"), hardware_product="Jupiter")
        with patch("py_modules.config.atomic_write_json", side_effect=PermissionError("read-only")):
            first = other.get_status()["device_id"]
            self.assertEqual(other.get_status()["device_id"], first)

    def test_snapshot_reads_never_follow_a_directory_swapped_for_a_link(self) -> None:
        source, target = self._backup_pair()
        (source.paths.all_settings_dir / "SDH-CssLoader" / "omitted").symlink_to("missing")
        self.assertTrue(source.push_snapshot()["ok"])  # Incomplete backup: merges local files.
        secret_dir = self.tmp_path / "root-only"
        secret_dir.mkdir()
        (secret_dir / "secret").write_bytes(b"root secret")
        local = target.paths.all_settings_dir / "SDH-CssLoader"
        (local / "sub").mkdir()
        (local / "sub" / "file").write_bytes(b"local")
        real_stat = os.stat

        def swap_after_check(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if path == "sub" and kwargs.get("dir_fd") is not None and not (local / "sub").is_symlink():
                (local / "sub").rename(local / "moved")
                (local / "sub").symlink_to(secret_dir)
            return info

        def reset() -> None:
            if (local / "sub").is_symlink():
                (local / "sub").unlink()
                (local / "moved").rename(local / "sub")

        options = dict(remote_device_id="source", trigger_restart=False,
                       selections=[{"folder_name": "SDH-CssLoader", "import_settings": True}])
        with patch("py_modules.installer.os.stat", side_effect=swap_after_check):
            result = target.apply_pull(**options)
        self.assertIn("File changed while reading: sub", result["error"])
        reset()
        self.assertFalse(target.paths.rollback_archive_path.exists())
        self.assertEqual((local / "sub" / "file").read_bytes(), b"local")

        with patch("py_modules.installer.os.stat", side_effect=swap_after_check):
            with self.assertRaisesRegex(InstallError, "File changed while reading"):
                create_rollback_snapshot(target.paths, affected_plugins=[], affected_settings=["SDH-CssLoader"],
                                         remote_device_id="source")
        reset()
        self.assertFalse(target.paths.rollback_archive_path.exists())
        self.assertNotIn(b"root secret", b"".join(p.read_bytes() for p in local.rglob("*") if p.is_file()))

    def test_undo_restores_nothing_when_a_later_step_fails(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        css_settings = paths.all_settings_dir / "SDH-CssLoader"
        result = target.apply_pull(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": "SDH-CssLoader", "install_plugin": True, "import_settings": True},
            {"folder_name": "Local-Only-Helper", "uninstall_local": True},
        ])
        self.assertTrue(result["ok"], result)
        css_package = paths.plugins_dir / "SDH-CssLoader" / "package.json"
        imported_package = css_package.read_bytes()
        imported_settings = (css_settings / "config.json").read_bytes()
        moved = self.tmp_path / "moved-settings"
        css_settings.rename(moved)
        css_settings.symlink_to(moved)
        result = target.undo_last_pull(trigger_restart=False)
        self.assertIn("Expected a settings directory", result["error"])
        self.assertIn("current files were kept", result["error"])
        self.assertEqual(css_package.read_bytes(), imported_package)
        self.assertFalse((paths.plugins_dir / "Local-Only-Helper").exists())
        self.assertTrue(css_settings.is_symlink())
        self.assertEqual((moved / "config.json").read_bytes(), imported_settings)
        self.assertTrue(paths.rollback_available())

    def test_failed_undo_recovery_keeps_the_only_copy_of_current_settings(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        first = paths.all_settings_dir / "First"
        create_rollback_snapshot(paths, affected_plugins=[], affected_settings=["First", "SDH-CssLoader"],
                                 remote_device_id="source")
        first.mkdir()
        (first / "current").write_bytes(b"edited after import")

        def restart_plugin_then_fail(*_args):
            # Undo moved First aside. A running plugin recreates it before the next swap fails.
            first.mkdir()
            (first / "defaults").touch()
            raise OSError("swap failed")

        with patch("py_modules.installer._exchange_directories", side_effect=restart_plugin_then_fail):
            result = target.undo_last_pull(trigger_restart=False)
        self.assertIn("Restoring the current files also failed", result["error"])
        self.assertTrue((first / "defaults").exists())
        private = paths.rollback_archive_path.parent
        copies = list(private.glob("*/previous-settings/First/current"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b"edited after import")
        recovery = copies[0].parents[2]
        self.assertEqual(recovery.stat().st_mode & 0o777, 0o700)
        self.assertIn(str(recovery), result["error"])
        self.assertTrue(paths.rollback_available())

    def test_undo_receipt_failure_keeps_import_and_allows_retry(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        result = target.apply_pull(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": "SDH-CssLoader", "install_plugin": True, "import_settings": True},
            {"folder_name": "Custom-Sideload-Tool", "install_plugin": True, "import_settings": True},
            {"folder_name": "Local-Only-Helper", "uninstall_local": True},
        ])
        self.assertTrue(result["ok"], result)
        removed = paths.plugins_dir / "Local-Only-Helper"
        imported = [paths.plugins_dir / "SDH-CssLoader" / "package.json",
                    paths.all_settings_dir / "SDH-CssLoader" / "config.json",
                    paths.plugins_dir / "Custom-Sideload-Tool" / "plugin.json",
                    paths.all_settings_dir / "custom-sideload-tool" / "settings.json",
                    paths.receipt_path]
        before = {path: path.read_bytes() for path in imported}
        with patch("py_modules.installer.atomic_write_json", side_effect=OSError(errno.ENOSPC, "disk full")), \
                patch("main.trigger_detached_decky_restart") as restart:
            result = target.undo_last_pull()
        self.assertIn("disk full", result["error"])
        restart.assert_not_called()
        self.assertFalse(removed.exists())
        self.assertEqual({path: path.read_bytes() for path in imported}, before)
        self.assertEqual(list(paths.rollback_archive_path.parent.iterdir()), [paths.rollback_archive_path])
        self.assertTrue(target.undo_last_pull(trigger_restart=False)["ok"])
        self.assertTrue(removed.is_dir())
        self.assertEqual(target.get_status()["pending_receipt"]["action"], "rollback")

    def test_undo_replaces_a_new_settings_link_without_following_it(self) -> None:
        _, target = self._backup_pair()
        new_settings = target.paths.all_settings_dir / "custom-sideload-tool"
        result = target.apply_pull(remote_device_id="source", trigger_restart=False, selections=[
            {"folder_name": "Custom-Sideload-Tool", "import_settings": True},
        ])
        self.assertTrue(result["ok"], result)
        outside = self.tmp_path / "outside"
        outside.mkdir()
        (outside / "keep").write_bytes(b"keep")
        shutil.rmtree(new_settings)
        new_settings.symlink_to(outside)
        self.assertTrue(target.undo_last_pull(trigger_restart=False)["ok"])
        self.assertFalse(new_settings.exists() or new_settings.is_symlink())
        self.assertEqual((outside / "keep").read_bytes(), b"keep")

    def test_plugins_with_links_and_hardlinks_can_be_backed_up_and_restored(self) -> None:
        _, target = self._backup_pair()
        plugin = target.paths.plugins_dir / "Local-Only-Helper"
        outside = self.tmp_path / "outside-file"
        outside.write_bytes(b"outside")
        (plugin / "bin").mkdir()
        (plugin / "bin" / "python3").write_bytes(b"interpreter")
        (plugin / "bin" / "python").symlink_to("python3")
        (plugin / "bin" / "absolute").symlink_to(outside)
        (plugin / "bin" / "plugin.json").symlink_to("../plugin.json")
        os.link(plugin / "bin" / "python3", plugin / "bin" / "hardlink")
        options = dict(remote_device_id="source", trigger_restart=False,
                       selections=[{"folder_name": plugin.name, "uninstall_local": True}])
        with patch("py_modules.installer._resolve_decky_user_ids", return_value=(1000, 1000)), \
                patch("py_modules.installer.os.chown"):
            result = target.apply_pull(**options)
            self.assertTrue(result["ok"], result)
            self.assertFalse(plugin.exists())
            result = target.undo_last_pull(trigger_restart=False)
            self.assertTrue(result["ok"], result)
        self.assertEqual(os.readlink(plugin / "bin" / "python"), "python3")
        self.assertEqual(os.readlink(plugin / "bin" / "absolute"), str(outside))
        self.assertEqual(os.readlink(plugin / "bin" / "plugin.json"), "../plugin.json")
        self.assertEqual((plugin / "bin" / "hardlink").read_bytes(), b"interpreter")
        self.assertEqual(outside.read_bytes(), b"outside")
        self.assertTrue((plugin / "plugin.json").is_file())

    def test_import_rejects_linked_plugin_manifest_before_replacing_snapshot(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        plugin = paths.plugins_dir / "Local-Only-Helper"
        manifest = plugin / "plugin.json"
        create_rollback_snapshot(paths, affected_plugins=[plugin.name], affected_settings=[], remote_device_id="source")
        original = paths.rollback_archive_path.read_bytes()
        manifest.rename(plugin / "manifest.json")
        manifest.symlink_to("manifest.json")
        result = target.apply_pull(remote_device_id="source", trigger_restart=False,
                                   selections=[{"folder_name": plugin.name, "uninstall_local": True}])
        self.assertFalse(result["ok"], result)
        self.assertIn("plugin.json", result["error"])
        self.assertTrue(manifest.is_symlink())
        self.assertEqual(paths.rollback_archive_path.read_bytes(), original)

    def test_undo_rejects_archived_plugin_manifest_link_before_changing_files(self) -> None:
        _, target = self._backup_pair()
        paths = target.paths
        plugin = paths.plugins_dir / "Local-Only-Helper"
        result = target.apply_pull(remote_device_id="source", trigger_restart=False,
                                   selections=[{"folder_name": plugin.name, "uninstall_local": True}])
        self.assertTrue(result["ok"], result)
        archive = paths.rollback_archive_path
        with tarfile.open(fileobj=io.BytesIO(archive.read_bytes()), mode="r:gz") as src, \
                tarfile.open(archive, "w:gz") as dst:
            for member in src:
                if member.name == f"plugins/{plugin.name}/plugin.json":
                    member.type, member.linkname, member.size = tarfile.SYMTYPE, "package.json", 0
                dst.addfile(member, src.extractfile(member) if member.isfile() else None)
        result = target.undo_last_pull(trigger_restart=False)
        self.assertFalse(result["ok"], result)
        self.assertIn("plugin.json", result["error"])
        self.assertFalse(plugin.exists())
        self.assertEqual(target.get_status()["pending_receipt"]["action"], "pull")

    def test_snapshot_manifest_leaves_out_decky_sync_itself(self) -> None:
        _, target = self._backup_pair()
        self_dir = target.paths.plugins_dir / "decky-sync"
        self_dir.mkdir(exist_ok=True)
        create_rollback_snapshot(target.paths, affected_plugins=["decky-sync", "Local-Only-Helper"],
                                 affected_settings=["decky-sync"], remote_device_id="source")
        result = restore_rollback_snapshot(target.paths)
        self.assertTrue(result["restored"])
        self.assertTrue(self_dir.is_dir())
        self.assertTrue((target.paths.plugins_dir / "Local-Only-Helper" / "plugin.json").is_file())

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

    def test_backup_retries_from_other_devices_commit_without_reuploading(self):
        source, target = self._backup_pair()
        transport = source.github._transport
        uploaded = []
        other = {}

        def race(method, url, headers, body, timeout):
            if method == "POST" and url.endswith("/git/blobs"):
                uploaded.append(body)
            if method == "PATCH" and not other:
                other.update(target.push_snapshot())
                self.assertTrue(other["ok"], other)
            return transport(method, url, headers, body, timeout)

        with patch.object(source.github, "_transport", side_effect=race):
            result = source.push_snapshot(["PowerTools"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.gh_server.commits[result["commit_sha"]]["parents"], [other["commit_sha"]])
        self.assertEqual(len(uploaded), len(set(uploaded)))
        self.assertEqual(result["uploaded_blobs"], len(uploaded))
        self.assertEqual({d["device_id"] for d in source.list_remote_devices()["devices"]}, {"source", "target"})
        self.assertNotIn("PowerTools", [i["folder_name"] for i in target.compute_diff("source")["items"]])
        self.assertTrue(source.compute_diff("target")["ok"])

    def test_backup_keeps_a_competing_snapshot_with_the_same_device_id(self):
        source, target = self._backup_pair()
        target.update_device_config(device_id="source")
        transport = source.github._transport
        other = {}

        def race(method, *args):
            if method == "PATCH" and not other:
                other.update(target.push_snapshot())
                self.assertTrue(other["ok"], other)
            return transport(method, *args)

        with patch.object(source.github, "_transport", side_effect=race):
            result = source.push_snapshot(["PowerTools"])
        self.assertFalse(result["ok"])
        self.assertIn("Device Folder ID", result["error"])
        self.assertEqual(self.gh_server.refs["testdeckuser/decky-sync-vault:main"]["sha"], other["commit_sha"])
        self.assertEqual(source.get_status()["excluded_plugins"], [])

    def test_backup_bounds_fast_forward_retries_and_surfaces_other_errors(self):
        source, _ = self._backup_pair()
        transport = source.github._transport
        for status, message, expected in [(409, "Update is not a fast forward", 3),
                                          (422, "Protected branch update failed", 1)]:
            calls = []

            def rejected(method, url, headers, body, timeout):
                if method == "PATCH":
                    calls.append(json.loads(body))
                    return status, json.dumps({"message": message}).encode()
                return transport(method, url, headers, body, timeout)

            with patch.object(source.github, "_transport", side_effect=rejected):
                result = source.push_snapshot(["PowerTools"])
            self.assertFalse(result["ok"])
            self.assertEqual(len(calls), expected)
            self.assertTrue(all(c["force"] is False for c in calls))
            self.assertIn("try again" if expected > 1 else message, result["error"])

    def test_backup_rechecks_privacy_before_retrying(self):
        source, _ = self._backup_pair()
        transport = source.github._transport
        calls = []

        def became_public(method, *args):
            if method == "PATCH":
                calls.append(method)
                self.gh_server.repos["testdeckuser/decky-sync-vault"]["private"] = False
                return 422, b'{"message":"Update is not a fast-forward"}'
            return transport(method, *args)

        with patch.object(source.github, "_transport", side_effect=became_public):
            result = source.push_snapshot(["PowerTools"])
        self.assertIn("PUBLIC", result["error"])
        self.assertEqual(calls, ["PATCH"])

    def test_first_backups_share_the_vault_marker_and_keep_both_devices(self):
        source = self._new_service("source", "Galileo")
        target = self._new_service("target", "Jupiter")
        populate_mock_deck_a(source.paths)
        populate_mock_deck_b(target.paths)
        for device in (source, target):
            self.assertTrue(device.quick_connect_pat("ghp_mock_secret")["ok"])
        transport = source.github._transport
        other = {}

        def race(method, *args):
            if method == "PATCH" and not other:
                other.update(target.push_snapshot())
                self.assertTrue(other["ok"], other)
            return transport(method, *args)

        with patch.object(source.github, "_transport", side_effect=race):
            result = source.push_snapshot()
        self.assertTrue(result["ok"], result)
        self.assertEqual({d["device_id"] for d in source.list_remote_devices()["devices"]}, {"source", "target"})

    def test_duplicate_local_backup_is_refused_while_first_is_uploading(self):
        source, _ = self._backup_pair()
        push = source.github.push_device_snapshot
        second = {}

        def overlap(**kwargs):
            if not second:
                second["started"] = True
                second.update(source.push_snapshot(["SDH-CssLoader"]))
            return push(**kwargs)

        with patch.object(source.github, "push_device_snapshot", side_effect=overlap):
            self.assertTrue(source.push_snapshot(["PowerTools"])["ok"])
        self.assertFalse(second["ok"])
        self.assertIn("already", second["error"])
        self.assertTrue(source.push_snapshot([])["ok"])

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

        custom = deck_b.paths.plugins_dir / "Custom-Sideload-Tool"
        custom.mkdir()
        (custom / "main.py").write_bytes(b"original")
        original_inode = custom.stat().st_ino
        rename = os.rename

        def fail_install(src, dst, *args, **kwargs):
            if Path(src).parent.name == "plugins" and Path(dst).name == custom.name:
                raise OSError(errno.EIO, "plugin rename failed")
            return rename(src, dst, *args, **kwargs)

        with patch("py_modules.installer.os.rename", side_effect=fail_install), \
                patch("py_modules.installer.shutil.copytree", wraps=shutil.copytree) as copy:
            result = deck_b.apply_pull(
                remote_device_id="deck-a",
                selections=[
                    {"folder_name": "Local-Only-Helper", "uninstall_local": True},
                    {"folder_name": "SDH-CssLoader", "install_plugin": True},
                    {"folder_name": custom.name, "install_plugin": True},
                ],
                trigger_restart=False,
            )

        self.assertFalse(result["ok"])
        self.assertIn("plugin rename failed", result["error"])
        self.assertIn("Restored the pre-pull files", result["error"])
        copy.assert_not_called()
        self.assertEqual(custom.stat().st_ino, original_inode)
        self.assertEqual((custom / "main.py").read_bytes(), b"original")
        self.assertEqual(css_package.read_bytes(), original_package)
        self.assertEqual(local_plugin.read_bytes(), original_local_plugin)
        self.assertIsNone(deck_b.get_status()["pending_receipt"])

    def test_shared_settings_import_once_and_undo(self) -> None:
        source, target = self._backup_pair()
        companion = source.paths.plugins_dir / "Tool-Companion"
        companion.mkdir()
        (companion / "plugin.json").write_text('{"name":"Tool Companion"}')
        (companion / "package.json").write_text('{"name":"custom-sideload-tool"}')
        self.assertTrue(source.push_snapshot()["ok"])
        shared = "custom-sideload-tool"
        local = target.paths.all_settings_dir / shared / "settings.json"
        local.parent.mkdir()
        local.write_bytes(b"local")
        expected = (source.paths.all_settings_dir / shared / local.name).read_bytes()
        diff = target.compute_diff("source")
        selections = [
            {"folder_name": item["folder_name"], "install_plugin": item["default_install_plugin"],
             "import_settings": item["default_import_settings"]}
            for item in diff["items"] if item["settings_folder"] == shared
        ]
        self.assertEqual(len(selections), 2)
        with patch.object(target.github, "get_blob_bytes", wraps=target.github.get_blob_bytes) as reads:
            result = target.apply_pull(remote_device_id="source", trigger_restart=False,
                                       require_preview=True, selections=selections)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["receipt"]["imported_settings"], [shared])
        self.assertCountEqual(result["receipt"]["installed_plugins"], ["Custom-Sideload-Tool", companion.name])
        self.assertEqual([call.args[-1] for call in reads.call_args_list].count(compute_git_blob_sha1(expected)), 1)
        self.assertEqual(local.read_bytes(), expected)
        progress = target.get_pull_progress()
        self.assertEqual(progress["current"], progress["total"])
        self.assertTrue(target.undo_last_pull(trigger_restart=False)["ok"])
        self.assertEqual(local.read_bytes(), b"local")

    def test_conflicting_shared_settings_preserve_live_files_and_undo(self) -> None:
        _, target = self._backup_pair()
        local = target.paths.all_settings_dir / "SDH-CssLoader" / "config.json"
        original = local.read_bytes()
        archive = create_rollback_snapshot(target.paths, affected_plugins=[], affected_settings=[local.parent.name],
                                           remote_device_id="previous")
        before = archive.read_bytes()
        snapshot = target.github.fetch_remote_device_snapshot(
            token="ghp_mock_secret", owner="testdeckuser", repo="decky-sync-vault",
            branch="main", remote_device_id="source")
        first = next(p for p in snapshot["plugins"] if p["folder_name"] == local.parent.name)
        for change in ({"settings_complete": False}, {"settings_hashes": {"config.json": "0" * 64}},
                       {"settings_blobs": {"config.json": "1" * 40}}):
            with self.subTest(change=change):
                second = {**first, "folder_name": "Companion", **change}
                with self.assertRaisesRegex(InstallError, "Conflicting settings"):
                    apply_pull_plan(
                        paths=target.paths, remote_snapshot={"plugins": [first, second]},
                        selections=[{"folder_name": p["folder_name"], "import_settings": True}
                                    for p in (first, second)],
                        github_client=target.github, token="ghp_mock_secret", owner="testdeckuser",
                        repo="decky-sync-vault", trigger_restart=False)
                self.assertEqual(local.read_bytes(), original)
                self.assertEqual(archive.read_bytes(), before)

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

    def test_zip_extraction_stays_pinned_when_plugins_directory_moves(self) -> None:
        plugins = self.tmp_path / "plugins"
        plugins.mkdir()
        moved = self.tmp_path / "moved"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("Plugin/plugin.json", b"{}")
            archive.writestr("Plugin/dist/index.js", b"ok")
        original_open = zipfile.ZipFile.open

        def move_before_write(archive, *args, **kwargs):
            if not moved.exists():
                plugins.rename(moved)
                plugins.mkdir()
            return original_open(archive, *args, **kwargs)

        fd = os.open(plugins, os.O_DIRECTORY)
        try:
            with patch.object(zipfile.ZipFile, "open", move_before_write):
                safe_extract_zip(buf.getvalue(), Path(f"/proc/self/fd/{fd}/Plugin"), "Plugin")
        finally:
            os.close(fd)
        self.assertEqual((moved / "Plugin/plugin.json").read_bytes(), b"{}")
        self.assertEqual((moved / "Plugin/dist/index.js").read_bytes(), b"ok")
        self.assertEqual(list(plugins.iterdir()), [])

    def test_zip_duplicate_entries_keep_the_last_copy(self) -> None:
        buf = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(buf, "w") as archive:
                archive.writestr("Plugin/dist/index.js", b"old")
                archive.writestr("Plugin/plugin.json", b"{}")
                archive.writestr("Plugin/./plugin.json", b'{"name": "new"}')
                archive.writestr("Plugin/dist/index.js", b"new")
        dest = self.tmp_path / "Plugin"
        safe_extract_zip(buf.getvalue(), dest, "Plugin")
        self.assertEqual((dest / "dist/index.js").read_bytes(), b"new")
        self.assertEqual((dest / "plugin.json").read_bytes(), b'{"name": "new"}')

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("Plugin/dist", b"file")
            archive.writestr("Plugin/dist/index.js", b"js")
        with self.assertRaisesRegex(InstallError, "Conflicting ZIP entries"):
            safe_extract_zip(buf.getvalue(), dest, "Plugin")

    def test_zip_rejects_absolute_entries_and_links_before_extraction(self) -> None:
        link = zipfile.ZipInfo("Plugin/link")
        link.external_attr = 0o120777 << 16
        for name in ("/absolute.txt", link):
            with self.subTest(name=name):
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as archive:
                    archive.writestr(name, b"target")
                with self.assertRaises(InstallError):
                    safe_extract_zip(buf.getvalue(), self.tmp_path / "Plugin", "Plugin")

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
