import test from "node:test";
import assert from "node:assert/strict";
import { watchQuickAccess } from "../src/utils/quickAccess.ts";

import {
  automaticBackupLabel,
  backupVersionLabel,
  buildDefaultSelections,
  formatRelativeTime,
  formatSettingsDiffDetails,
  getStatusColor,
  getStatusLabel,
  groupDiffItems,
  remoteDeviceLabel,
  summarizePullPlan,
} from "../src/utils/syncHelpers.ts";

const SAMPLE_ITEMS = [
  {
    folder_name: "SDH-CssLoader",
    display_name: "CSS Loader",
    author: "SuchMemeManySkill",
    status: "version_mismatch",
    source_type: "store",
    requires_root: true,
    hardware_sensitive: false,
    hardware_warning: false,
    can_install: true,
    local_version: "2.0.0",
    remote_version: "2.1.3",
    has_remote_settings: true,
    has_local_settings: true,
    settings_folder: "SDH-CssLoader",
    settings_diff: {
      differs: true,
      added: ["extra.json"],
      modified: ["config.json"],
      removed: [],
      remote_file_count: 2,
      local_file_count: 1,
    },
    default_install_plugin: true,
    default_import_settings: true,
    default_uninstall_local: false,
  },
  {
    folder_name: "PowerTools",
    display_name: "PowerTools",
    author: "NGnius",
    status: "missing_locally",
    source_type: "store",
    requires_root: true,
    hardware_sensitive: true,
    hardware_warning: true,
    can_install: true,
    local_version: null,
    remote_version: "1.5.0",
    has_remote_settings: true,
    has_local_settings: false,
    settings_folder: "PowerTools",
    settings_diff: {
      differs: true,
      added: ["profiles.json"],
      modified: [],
      removed: [],
      remote_file_count: 1,
      local_file_count: 0,
    },
    default_install_plugin: false,
    default_import_settings: false,
    default_uninstall_local: false,
  },
  {
    folder_name: "Local-Only-Helper",
    display_name: "Local Only Helper",
    author: "DeckUser",
    status: "local_only",
    source_type: "sideloaded",
    requires_root: false,
    hardware_sensitive: false,
    hardware_warning: false,
    can_install: false,
    local_version: "1.0.0",
    remote_version: null,
    has_remote_settings: false,
    has_local_settings: false,
    settings_folder: "Local-Only-Helper",
    settings_diff: {
      differs: false,
      added: [],
      modified: [],
      removed: [],
      remote_file_count: 0,
      local_file_count: 0,
    },
    default_install_plugin: false,
    default_import_settings: false,
    default_uninstall_local: false,
  },
];

test("formatRelativeTime formats ISO timestamps accurately", () => {
  const now = Date.UTC(2026, 10, 30, 9, 0, 0);
  assert.equal(formatRelativeTime("", now), "Never backed up");
  assert.equal(formatRelativeTime("2026-11-30T08:59:30Z", now), "Just now");
  assert.equal(formatRelativeTime("2026-11-30T08:45:00Z", now), "15m ago");
  assert.equal(formatRelativeTime("2026-11-30T06:00:00Z", now), "3h ago");
  assert.equal(formatRelativeTime("2026-11-27T09:00:00Z", now), "3d ago");
});

test("buildDefaultSelections, groupDiffItems, and summarizePullPlan", () => {
  const selections = buildDefaultSelections(SAMPLE_ITEMS);
  assert.equal(selections["SDH-CssLoader"].install_plugin, true);
  assert.equal(selections["SDH-CssLoader"].import_settings, true);
  assert.equal(selections["PowerTools"].install_plugin, false);
  assert.equal(selections["Local-Only-Helper"].uninstall_local, false);

  const grouped = groupDiffItems(SAMPLE_ITEMS);
  assert.equal(grouped.version_mismatch.length, 1);
  assert.equal(grouped.missing_locally.length, 1);
  assert.equal(grouped.local_only.length, 1);
  assert.equal(grouped.identical.length, 0);

  const summary = summarizePullPlan(SAMPLE_ITEMS, selections);
  assert.equal(summary.installCount, 1);
  assert.equal(summary.settingsCount, 1);
  assert.equal(summary.uninstallCount, 0);
  assert.equal(summary.untouchedLocalCount, 1);
  assert.equal(summary.hardwareWarningSelectedCount, 0);
  assert.equal(summary.hasActions, true);
  assert.match(summary.summaryText, /Install\/update 1 plugin/);
  assert.match(summary.summaryText, /leave 1 local-only plugin untouched/);
});

test("labels, colors, and settings diff formatting", () => {
  assert.equal(getStatusLabel("missing_locally"), "Missing Locally");
  assert.equal(getStatusLabel("identical"), "Identical");
  assert.equal(getStatusColor("identical"), "#4ade80");
  assert.equal(formatSettingsDiffDetails(SAMPLE_ITEMS[0]), "+1 new · ~1 changed");
  assert.equal(formatSettingsDiffDetails(SAMPLE_ITEMS[2]), "No settings in snapshot");
});

test("backup labels use local time and distinguish versions from the same second", () => {
  const date = "2026-12-20T11:00:00Z";
  const revision = "abcdef0123456789".repeat(2) + "abcdef01";
  const first = backupVersionLabel({ date, revision });
  assert.equal(first, `${new Date(date).toLocaleString()} · abcdef01`);
  assert.notEqual(first, backupVersionLabel({ date, revision: "b".repeat(40) }));
  assert.equal(backupVersionLabel({ date: "", revision }), "Unknown date · abcdef01");
});

test("device picker distinguishes identical names using the vault folder ID", () => {
  const first = { device_id: "steam-deck-lcd-123", display_name: "Steam Deck LCD", plugin_count: 2, last_pushed_at: "" };
  const second = { ...first, device_id: "steam-deck-lcd-456" };
  assert.match(remoteDeviceLabel(first, [first]), /^Steam Deck LCD /);
  assert.match(remoteDeviceLabel(first, [first, second]), /^steam-deck-lcd-123 /);
  assert.match(remoteDeviceLabel(second, [first, second]), /^steam-deck-lcd-456 /);
});

test("Heroic-only imports are actionable and independent from plugin and raw settings", () => {
  const item = {...SAMPLE_ITEMS[0], folder_name: "decky-heroic-integration", heroic: true,
    default_install_plugin: false, default_import_settings: false, has_remote_settings: false,
    portable_counts: { manual: 1, favorite: 3, hidden: 2 }, portable_defaults: ["manual", "favorite"]};
  const selection = buildDefaultSelections([item]);
  const hero = selection[item.folder_name];
  assert.deepEqual(hero.portable, ["manual", "favorite"]);
  assert.match(formatSettingsDiffDetails(item), /local decisions/);
  assert.equal(summarizePullPlan([item], selection).hasActions, true);
  assert.match(summarizePullPlan([item], selection).summaryText, /2 Heroic categories/);
  hero.portable = [];
  assert.equal(summarizePullPlan([item], selection).hasActions, false);
});

test("automatic backup status distinguishes pending, waiting, retries and no changes", () => {
  const status = { automatic: { enabled: false }, next_check: 0, backup_message: "" };
  const label = () => automaticBackupLabel(status, 100000);
  assert.equal(label(), "Off");
  status.automatic.enabled = true;
  assert.equal(label(), "Backup pending");
  status.backup_message = "Waiting for external power.";
  assert.equal(label(), status.backup_message);
  status.next_check = 400;
  status.backup_message = "Check your connection.";
  assert.equal(label(), "Check your connection. Next check in 5m");
  status.next_check = 100 + 86400;
  status.backup_message = "No changes found.";
  assert.equal(label(), "No changes found. Next check in 24h");
});

test("Quick Access backup labels distinguish idle, queued and combined modes", () => {
  const status = { automatic: { enabled: true, trigger: "qam" }, next_check: null, backup_message: "" };
  assert.equal(automaticBackupLabel(status), "Next check when Quick Access closes");
  status.next_check = 0;
  assert.equal(automaticBackupLabel(status), "Backup pending");
  status.automatic.trigger = "both";
  status.next_check = 3600;
  assert.equal(automaticBackupLabel(status, 0), "On Quick Access close or in 1h");
});

test("Quick Access visibility coalesces rapid closes and ignores startup and dismount", (t) => {
  t.mock.timers.enable({ apis: ["setInterval", "setTimeout"] });
  let closes = 0;
  const doc = Object.assign(new EventTarget(), { hidden: true });
  const show = (visible) => {
    doc.hidden = !visible;
    doc.dispatchEvent(new Event("visibilitychange"));
  };
  const stop = watchQuickAccess(() => doc, () => undefined, () => ++closes);
  t.mock.timers.tick(4000);
  assert.equal(closes, 0);
  show(true);
  show(true);
  t.mock.timers.tick(4000);
  assert.equal(closes, 0);
  show(false);
  t.mock.timers.tick(1000);
  show(true);
  show(false);
  t.mock.timers.tick(2999);
  assert.equal(closes, 0);
  t.mock.timers.tick(1);
  assert.equal(closes, 1);
  show(true);
  show(false);
  stop();
  show(true);
  show(false);
  t.mock.timers.tick(4000);
  assert.equal(closes, 1);
});

test("embedded Quick Access waits for an actual menu close across tab and window changes", (t) => {
  t.mock.timers.enable({ apis: ["setInterval", "setTimeout"] });
  let open = true;
  let closes = 0;
  const stop = watchQuickAccess(() => undefined, () => open, () => ++closes);
  t.mock.timers.tick(300);
  open = undefined;
  t.mock.timers.tick(4000);
  assert.equal(closes, 0);
  open = false;
  t.mock.timers.tick(300);
  t.mock.timers.tick(3000);
  assert.equal(closes, 1);
  stop();
});

test("settings summary shows counts only and preserves recommendations", () => {
  const item = { ...SAMPLE_ITEMS[0], settings_diff: {
    ...SAMPLE_ITEMS[0].settings_diff, added: ["new.json"], removed: ["old.json"],
  }};
  const selected = buildDefaultSelections([item]);
  assert.equal(formatSettingsDiffDetails(item), "+1 new · ~1 changed · -1 local extra");
  assert.match(formatSettingsDiffDetails({ ...item, heroic: true }), /raw device settings stay local/);
  assert.equal(formatSettingsDiffDetails(SAMPLE_ITEMS[2]), "No settings in snapshot");
  assert.match(formatSettingsDiffDetails({ ...item, settings_diff: { ...item.settings_diff, differs: false } }), /match$/);
  assert.deepEqual(buildDefaultSelections([item]), selected);
});
