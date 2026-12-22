import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { watchQuickAccess } from "../src/utils/quickAccess.ts";

import { findFocus, recordFocus } from "../src/utils/listFocus.ts";
import {
  automaticBackupLabel,
  backupFolder,
  backupDateLabel,
  backupFrequency,
  backupHealth,
  backupPrompt,
  backupVersionLabel,
  buildDefaultSelections,
  describeDiffItem,
  describeFailure,
  describeReceipt,
  describeSelection,
  describeSettingsImport,
  formatRelativeTime,
  formatSettingsDiffDetails,
  groupDiffItems,
  installAction,
  isHandheld,
  plural,
  remoteDeviceName,
  summarizePullPlan,
  undoLabel,
  undoSource,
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

test("plugin rows and settings differences read clearly", () => {
  assert.equal(describeDiffItem(SAMPLE_ITEMS[0]), "Update from v2.0.0 to v2.1.3");
  assert.equal(describeDiffItem(SAMPLE_ITEMS[1]), "Not installed · v1.5.0");
  assert.equal(describeDiffItem(SAMPLE_ITEMS[2]), "Only on this device · v1.0.0");
  assert.equal(describeDiffItem({ ...SAMPLE_ITEMS[0], status: "identical" }), "Matches this device · v2.0.0");
  assert.equal(describeDiffItem({ ...SAMPLE_ITEMS[0], status: "settings_differ" }), "Settings differ · +1 new · ~1 changed");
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
  assert.equal(remoteDeviceName(first, [first]), "Steam Deck LCD");
  assert.equal(remoteDeviceName(first, [first, second]), "steam-deck-lcd-123");
  assert.equal(remoteDeviceName(second, [first, second]), "steam-deck-lcd-456");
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

test("version changes are called downgrades only when the versions can be compared", () => {
  const action = (local_version, remote_version, status = "version_mismatch") =>
    installAction({ status, local_version, remote_version });
  assert.equal(action("1.9.0", "1.10.0"), "Update");
  assert.equal(action("1.10.0", "1.9.0"), "Downgrade");
  assert.equal(action("2.0", "2.0.1"), "Update");
  assert.equal(action("v1.2", "1.1"), "Downgrade");
  assert.equal(action("1.2.0-beta", "1.2.0"), "Switch");
  assert.equal(action("1.0", "1.0.0"), "Switch");
  assert.equal(action(null, "1.0.0", "missing_locally"), "Install");
  assert.equal(action("1.0.0", "1.0.0", "identical"), "Reinstall");
});

const NOW = Date.UTC(2026, 11, 21, 18);
const syncStatus = (change = {}) => ({
  authenticated: true, repo_configured: true, last_pushed_at: "2026-12-12T18:00:00Z",
  last_checked: NOW / 1000 - 7200, last_backup_warnings: 0, last_operation: null,
  backup_failed: false, backup_review: false, backup_message: "No changes found.",
  automatic: { enabled: true, trigger: "schedule", interval_hours: 24 }, ...change,
});

test("backup health separates the last check from the last upload", () => {
  const health = (change) => backupHealth(syncStatus(change), NOW);
  // An unchanged device must not look neglected.
  let result = health();
  assert.deepEqual([result.title, result.detail, result.lastBackup, result.healthy],
    ["Up to date", "Checked 2h ago", "Last backup 9d ago", true]);
  // Right after a backup, don't repeat the same timestamp as both Checked and Last backup.
  result = health({ last_pushed_at: new Date(NOW).toISOString(), last_checked: 0 });
  assert.deepEqual([result.title, result.detail, result.lastBackup, result.healthy],
    ["Up to date", "Last backup Just now", "Last backup Just now", true]);
  result = health({ automatic: { enabled: false } });
  assert.deepEqual([result.title, result.detail], ["Backed up", "Last backup 9d ago"]);
  result = health({ backup_failed: true, backup_review: true, backup_message: "A plugin is missing." });
  assert.deepEqual([result.title, result.warning, result.review, result.healthy],
    ["Needs your attention", "A plugin is missing.", true, false]);
  assert.match(health({ last_backup_warnings: 2 }).warning, /skipped some files/);
  assert.equal(health({ backup_message: "Waiting for external power." }).healthy, false);
  assert.equal(health({ backup_message: "Automatic backup in progress…" }).running, true);
  result = health({ last_pushed_at: "", last_checked: 0 });
  assert.deepEqual([result.title, result.detail, result.healthy], ["Vault connected", "No backups yet", false]);
  assert.equal(health({ authenticated: false, repo_configured: false }).title, "Connect GitHub");
  assert.equal(health({ repo_configured: false }).title, "Choose a private vault");
});

test("an import marks local files as changed until the next check", () => {
  const imported = (completed_at) => backupHealth(syncStatus({ last_operation: { action: "pull", completed_at } }), NOW);
  assert.equal(imported("2026-12-21T17:00:00Z").title, "Local files changed");
  assert.equal(imported("2026-12-21T15:00:00Z").title, "Up to date");
  const failed = (outcome) => backupHealth(syncStatus({ failure: { operation: "import", outcome, error: "" } }), NOW);
  assert.equal(failed("recovery").healthy, false);
  assert.equal(failed("restored").healthy, true);
});

test("a first or reviewed backup asks before uploading", () => {
  const prompt = (change, chosen = false) =>
    backupPrompt(syncStatus({ missing_plugins: [], config_reset: false, ...change }), chosen);
  assert.equal(prompt(), null);
  const first = prompt({ last_pushed_at: "" });
  assert.match(first.description, /API keys.*unencrypted.*Plugins to back up/);
  assert.doesNotMatch(first.description, /No changes found|exclusions were reset|replaces/);
  // The plugin list shows the same warning, so choosing there does not ask twice.
  assert.equal(prompt({ last_pushed_at: "" }, true), null);
  assert.match(prompt({ last_pushed_at: "", config_reset: true }).description, /exclusions were reset/);
  assert.doesNotMatch(prompt({ last_pushed_at: "", config_reset: true, excluded_plugins: ["TabMaster"] }).description,
    /every plugin is included/);
  // An automatic check that paused after a reset must not add a second prompt or claim to replace a backup.
  const paused = { last_pushed_at: "", config_reset: true, backup_review: true, backup_message: "Saved settings were reset." };
  assert.equal(prompt(paused, true), null);
  assert.deepEqual(prompt(paused), prompt({ last_pushed_at: "", config_reset: true }));
  const review = prompt({ backup_review: true, backup_message: "A plugin is missing.", missing_plugins: ["TabMaster"] }, true);
  assert.equal(review.confirm, "Back Up Anyway");
  assert.match(review.description, /^A plugin is missing\. Missing: TabMaster\. This replaces/);
  assert.doesNotMatch(review.description, /API keys/);
});

test("damaged settings are explained with and without a vault", () => {
  const reset = (change) => backupHealth(syncStatus({ config_reset: true, ...change }), NOW).reset;
  assert.match(reset(), /kept the old file\. Before backing up, check Plugins/);
  assert.match(reset({ repo_configured: false }), /Choose your vault again/);
  assert.equal(reset({ backup_review: true }), "");
  assert.equal(reset({ config_reset: false }), "");
});

test("undo names what it reverses", () => {
  const operation = { action: "pull", completed_at: "", source_display_name: "Living Room PC" };
  const undo = (source) => ({ undo: { saved_at: new Date().toISOString(), import: source }, last_operation: operation });
  assert.equal(undoLabel(undo(operation)), "Undo Last Import");
  assert.equal(undoSource(undo(operation)), "Living Room PC");
  const restore = { ...operation, source_revision: "abcdef0123" };
  assert.equal(undoLabel(undo(restore)), "Undo Last Restore");
  assert.equal(undoSource(undo(restore)), "Version abcdef01");
  // A snapshot from an unfinished import must not borrow the name of the last finished one.
  assert.equal(undoLabel(undo(null)), "Recover Previous Files");
  assert.equal(undoSource(undo(null)), "Saved before an import · Just now");
});

test("review says whether settings are replaced or merged and what happens to local files", () => {
  const item = { ...SAMPLE_ITEMS[0], settings_complete: true, settings_diff: {
    differs: true, added: [], modified: ["a"], removed: ["b", "c"], remote_file_count: 1, local_file_count: 3 } };
  assert.equal(describeSettingsImport(item), "Replace settings · 1 local file overwritten · 2 local files removed");
  assert.equal(describeSettingsImport({ ...item, settings_complete: false }),
    "Merge settings · 1 local file overwritten · other local files kept");
  assert.match(describeSettingsImport({ ...item, settings_unreadable: true }), /Effect on local files unknown/);
  assert.match(formatSettingsDiffDetails({ ...item, settings_unreadable: true }), /can't be compared/);

  const pick = (change) => ({ install_plugin: false, import_settings: false, uninstall_local: false, ...change });
  assert.deepEqual(describeSelection(item, pick()), []);
  assert.deepEqual(describeSelection({ ...item, local_version: "3.0.0" }, pick({ install_plugin: true, import_settings: true })),
    ["Downgrade from v3.0.0 to v2.1.3 (root)", describeSettingsImport(item)]);
  assert.deepEqual(describeSelection(SAMPLE_ITEMS[1], pick({ install_plugin: true })), ["Install v1.5.0 (root)"]);
  assert.deepEqual(describeSelection(SAMPLE_ITEMS[2], pick({ uninstall_local: true })), ["Remove plugin · Keep its settings"]);
});

test("a failed operation leads with the state of the local files", () => {
  const failed = (operation, outcome) => describeFailure({ operation, outcome, error: "Disk full.", stale: false });
  assert.equal(failed("import", "unchanged").title, "Import stopped. No local files changed");
  assert.equal(failed("restore", "restored").title, "Restore failed. Your previous files were put back");
  assert.equal(failed("undo", "restored").title, "Undo failed. Your current files were kept");
  assert.equal(failed("undo", "restored").detail, "Disk full.");
  assert.match(failed("import", "recovery").title, /Recovery needed/);
  assert.match(failed("import", "recovery").detail, /Keep the recovery folder.*Disk full/);
});

test("a running import is shown outside the wizard and blocks other actions", () => {
  const health = backupHealth(syncStatus({ import_running: { operation: "restore", percent: 40 } }), NOW);
  assert.deepEqual([health.title, health.running, health.healthy], ["Restoring… 40%", true, false]);
});

test("backup frequency, dates and device types", () => {
  const frequency = (automatic) => backupFrequency({ automatic: { enabled: true, trigger: "schedule", ...automatic } });
  assert.equal(frequency({ enabled: false }), "Off");
  assert.equal(frequency({ interval_hours: 24 }), "Daily");
  assert.equal(frequency({ interval_hours: 6 }), "Every 6h");
  assert.equal(frequency({ trigger: "qam" }), "On menu close");
  assert.equal(frequency({ trigger: "both", interval_hours: 168 }), "Weekly + menu close");
  // Local dates, so the result does not depend on the time zone.
  const now = new Date(2026, 0, 1, 12).getTime();
  assert.match(backupDateLabel(new Date(2026, 0, 1, 0, 5).toISOString(), now), /^Today, /);
  assert.match(backupDateLabel(new Date(2025, 11, 31, 23, 55).toISOString(), now), /^Yesterday, /);
  assert.match(backupDateLabel(new Date(2025, 11, 30, 9).toISOString(), now), /2025/);
  assert.equal(backupDateLabel("", now), "Unknown date");
  assert.equal(isHandheld("Galileo"), true);
  assert.equal(isHandheld("B650 AORUS ELITE"), false);
});

test("the review summary counts downgrades separately and starts with a capital", () => {
  const older = { ...SAMPLE_ITEMS[0], folder_name: "Older", local_version: "3.0.0" };
  const items = [...SAMPLE_ITEMS, older];
  const selections = buildDefaultSelections(items);
  selections.Older = { ...selections.Older, install_plugin: true, import_settings: false };
  const summary = summarizePullPlan(items, selections);
  assert.match(summary.summaryText, /^Install\/update 1 plugin, downgrade 1 plugin,/);
  assert.equal(summary.installCount, 2);

  selections["SDH-CssLoader"].install_plugin = false;
  assert.match(summarizePullPlan(items, selections).summaryText, /^Downgrade 1 plugin,/);
  const none = Object.fromEntries(Object.entries(selections).map(([key, sel]) => [key, {
    ...sel, install_plugin: false, import_settings: false, uninstall_local: false, portable: [],
  }]));
  assert.equal(summarizePullPlan(items, none).summaryText, "No changes selected.");
});

test("completion messages list only what changed, with correct plurals", () => {
  const receipt = { completed_at: "", action: "pull", source_device_id: "living-room", source_display_name: "Living Room PC",
    acknowledged: false };
  assert.equal(plural(1), "1 plugin");
  assert.equal(plural(0), "0 plugins");
  assert.deepEqual(describeReceipt({ ...receipt, installed_plugins: ["a"], imported_settings: [], uninstalled_plugins: ["b", "c"] }), {
    title: "Decky Sync Import Complete", body: "Installed 1 plugin, removed 2 plugins from Living Room PC.",
  });
  assert.deepEqual(describeReceipt({ ...receipt, source_revision: "0123456789abcdef", imported_settings: ["a"] }), {
    title: "Decky Sync Restore Complete", body: "Imported settings for 1 plugin from backup 01234567.",
  });
  assert.deepEqual(describeReceipt({ ...receipt, action: "rollback", restored_plugins: 1, restored_settings: 2 }), {
    title: "Decky Sync Undo Complete", body: "Restored 1 plugin, restored settings for 2 plugins.",
  });
});

// Keep these cases the same as test_device_folder_names in test_decky_sync.py.
test("the backup folder preview matches the backend", () => {
  for (const [name, folder] of [
    ["  Living Room PC ", "living-room-pc"], ["Deck__#2", "deck-2"], ["--a---b--", "a-b"], ["../etc", "etc"],
    ["Café", "caf"], ["日本", "steamos-device"], ["", "steamos-device"],
  ]) assert.equal(backupFolder(name), folder);
});

test("returning to a list finds the same control, even when rows moved", () => {
  const node = (row, children = []) => {
    const self = { dataset: row === undefined ? {} : { row }, children };
    self.querySelectorAll = selector => {
      const all = children.flatMap(child => [child, ...child.querySelectorAll("*")]);
      return selector === "*" ? all : all.filter(child => child.dataset.row !== undefined);
    };
    self.closest = () => row === undefined ? self.parent?.closest() ?? null : self;
    children.forEach(child => { child.parent = self; });
    return self;
  };
  const list = (...names) => node(undefined, names.map(name => node(name, [node(), node()])));
  const focus = { row: "", control: 0 };
  const before = list("one", "two");
  recordFocus(focus, before.children[1].children[1]);
  assert.deepEqual(focus, { row: "two", control: 1 });
  recordFocus(focus, before);
  assert.equal(focus.row, "two", "focus outside a row keeps the last row");

  const after = list("two", "one");
  assert.equal(findFocus(focus, after), after.children[0].children[1]);
  assert.equal(findFocus(focus, list("one")), undefined);
});

// Steam resets box-sizing to content-box, so padding widens a full-width control until it covers its neighbour.
test("full-width padded styles include their padding in the width", () => {
  const css = readFileSync(new URL("../src/components/styles.tsx", import.meta.url), "utf8");
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter(([, , body]) => /(^|[\s;])width: (100%|calc)/.test(body) && /(^|[\s;])padding/.test(body));
  assert.ok(rules.length >= 3);
  for (const [, selector, body] of rules) assert.match(body, /box-sizing: border-box/, selector.trim());
});
