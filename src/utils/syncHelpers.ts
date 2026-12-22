import type {
  BackupVersion, DeviceManifest, DiffItem, DiffStatus, HeroicChoice, OperationFailure, PluginStatus, PullReceipt,
  PullSelection,
} from "../types";

export const HEROIC_LABELS: Record<HeroicChoice, string> = {
  manual: "Manual Steam matches",
  auto: "Automatic Steam matches",
  manual_unmatched: "No Steam match choices",
  preferences: "Sync exclusions and allowances",
  collections: "Steam collections",
  favorite: "Favorites",
  hidden: "Hidden games",
};

export const SECRETS_WARNING =
  "Settings can contain secrets, such as API keys. They are uploaded unencrypted and stay in the vault’s history.";

export const DIFF_GROUP_ORDER: DiffStatus[] = [
  "missing_locally",
  "version_mismatch",
  "settings_differ",
  "local_only",
  "identical",
];

export const plural = (count: number, noun = "plugin") => `${count} ${noun}${count === 1 ? "" : "s"}`;

export function formatRelativeTime(isoTimestamp: string, nowMs: number = Date.now()): string {
  if (!isoTimestamp) {
    return "Never backed up";
  }
  const parsed = Date.parse(isoTimestamp);
  if (Number.isNaN(parsed)) {
    return isoTimestamp;
  }
  const diffSeconds = Math.max(0, Math.floor((nowMs - parsed) / 1000));
  if (diffSeconds < 60) {
    return "Just now";
  }
  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes < 60) {
    return `${diffMinutes}m ago`;
  }
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) {
    return `${diffHours}h ago`;
  }
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 30) {
    return `${diffDays}d ago`;
  }
  return new Date(parsed).toISOString().slice(0, 10);
}

export function backupVersionLabel({ date, revision }: BackupVersion): string {
  const timestamp = new Date(date);
  const label = Number.isNaN(timestamp.getTime()) ? "Unknown date" : timestamp.toLocaleString();
  return `${label} · ${revision.slice(0, 8)}`;
}

export function automaticBackupLabel(
  status: Pick<PluginStatus, "automatic" | "next_check" | "backup_message">,
  nowMs = Date.now()
): string {
  if (!status.automatic.enabled) return "Off";
  const next = nextCheckLabel(status, nowMs);
  if (!next) return status.backup_message || "Backup pending";
  return [status.backup_message, next].filter(Boolean).join(" ");
}

/** When the next automatic check runs, or an empty string when one is due now. */
export function nextCheckLabel(
  { automatic, next_check }: Pick<PluginStatus, "automatic" | "next_check">,
  nowMs = Date.now()
): string {
  if (next_check === null) return "Next check when Quick Access closes";
  const minutes = Math.ceil((next_check * 1000 - nowMs) / 60000);
  if (minutes <= 0) return "";
  const hours = Math.floor(minutes / 60);
  const time = [hours && `${hours}h`, minutes % 60 && `${minutes % 60}m`].filter(Boolean).join(" ");
  return automatic.trigger === "both" ? `On Quick Access close or in ${time}` : `Next check in ${time}`;
}

/** Local time that reads quickly in a list: "Today, 17:42". */
export function backupDateLabel(date: string, nowMs = Date.now()): string {
  const then = new Date(date);
  if (Number.isNaN(then.getTime())) return "Unknown date";
  const now = new Date(nowMs);
  const time = then.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  const day = then.toDateString() === now.toDateString() ? "Today"
    : then.toDateString() === yesterday.toDateString() ? "Yesterday"
    : then.toLocaleDateString([], {
      day: "numeric", month: "short", ...(then.getFullYear() !== now.getFullYear() && { year: "numeric" }),
    });
  return `${day}, ${time}`;
}

/** Devices with the same name are told apart by their vault folder. */
export function remoteDeviceName(device: DeviceManifest, devices: DeviceManifest[]): string {
  const duplicate = devices.some(
    (other) => other.device_id !== device.device_id && other.display_name === device.display_name
  );
  return duplicate ? device.device_id : device.display_name;
}

export function isHandheld(hardware: string): boolean {
  return /jupiter|galileo|steam deck|ally|legion go|claw|ayaneo|gpd|onexplayer|loki/i.test(hardware);
}

export function buildDefaultSelections(items: DiffItem[]): Record<string, PullSelection> {
  const map: Record<string, PullSelection> = {};
  for (const item of items) {
    map[item.folder_name] = {
      folder_name: item.folder_name,
      install_plugin: Boolean(item.default_install_plugin),
      ...(item.portable_defaults?.length ? { portable: item.portable_defaults } : {}),
      import_settings: Boolean(item.default_import_settings),
      uninstall_local: Boolean(item.default_uninstall_local),
    };
  }
  return map;
}

export function groupDiffItems(items: DiffItem[]): Record<DiffStatus, DiffItem[]> {
  const grouped: Record<DiffStatus, DiffItem[]> = {
    missing_locally: [],
    version_mismatch: [],
    settings_differ: [],
    local_only: [],
    identical: [],
  };
  for (const item of items) {
    grouped[item.status].push(item);
  }
  return grouped;
}

export interface PullPlanSummary {
  installCount: number;
  settingsCount: number;
  uninstallCount: number;
  untouchedLocalCount: number;
  hardwareWarningSelectedCount: number;
  hasActions: boolean;
  summaryText: string;
}

export function summarizePullPlan(
  items: DiffItem[],
  selections: Record<string, PullSelection>
): PullPlanSummary {
  let heroicCount = 0;
  let installCount = 0;
  let downgradeCount = 0;
  let settingsCount = 0;
  let uninstallCount = 0;
  let untouchedLocalCount = 0;
  let hardwareWarningSelectedCount = 0;

  for (const item of items) {
    const sel = selections[item.folder_name];
    if (!sel) {
      if (item.status === "local_only") {
        untouchedLocalCount += 1;
      }
      continue;
    }
    heroicCount += sel.portable?.length ?? 0;
    if (sel.install_plugin) {
      installCount += 1;
      if (installAction(item) === "Downgrade") downgradeCount += 1;
    }
    if (sel.import_settings) {
      settingsCount += 1;
    }
    if (item.status === "local_only") {
      if (sel.uninstall_local) {
        uninstallCount += 1;
      } else {
        untouchedLocalCount += 1;
      }
    }
    if (item.hardware_warning && (sel.install_plugin || sel.import_settings)) {
      hardwareWarningSelectedCount += 1;
    }
  }

  const parts: string[] = [];
  if (installCount > downgradeCount) parts.push(`install/update ${plural(installCount - downgradeCount)}`);
  if (downgradeCount > 0) parts.push(`downgrade ${plural(downgradeCount)}`);
  if (heroicCount > 0) {
    parts.push(`merge ${heroicCount} Heroic ${heroicCount === 1 ? "category" : "categories"}`);
  }
  if (settingsCount > 0) {
    parts.push(`import settings for ${settingsCount} plugin${settingsCount === 1 ? "" : "s"}`);
  }
  if (uninstallCount > 0) {
    parts.push(`remove ${uninstallCount} local-only plugin${uninstallCount === 1 ? "" : "s"}`);
  }
  if (untouchedLocalCount > 0) {
    parts.push(
      `leave ${untouchedLocalCount} local-only plugin${untouchedLocalCount === 1 ? "" : "s"} untouched`
    );
  }

  const hasActions = heroicCount > 0 || installCount > 0 || settingsCount > 0 || uninstallCount > 0;
  const text = parts.join(", ") + ".";
  const summaryText = hasActions ? text[0].toUpperCase() + text.slice(1) : "No changes selected.";

  return {
    installCount,
    settingsCount,
    uninstallCount,
    untouchedLocalCount,
    hardwareWarningSelectedCount,
    hasActions,
    summaryText,
  };
}

export function formatSettingsDiffDetails(item: DiffItem): string {
  if (item.heroic && item.status !== "local_only") {
    return Object.keys(item.portable_counts ?? {}).length
      ? "Heroic choices available · local decisions take priority"
      : "No portable choices · raw device settings stay local";
  }
  if (!item.has_remote_settings) {
    return "No settings in snapshot";
  }
  if (item.settings_unreadable) {
    return "Local settings can't be compared · Unchecked by default";
  }
  const { added, modified, removed, remote_file_count } = item.settings_diff;
  if (!item.settings_diff.differs) {
    return `${remote_file_count} settings file${remote_file_count === 1 ? "" : "s"} match`;
  }
  const parts: string[] = [];
  if (added.length > 0) {
    parts.push(`+${added.length} new`);
  }
  if (modified.length > 0) {
    parts.push(`~${modified.length} changed`);
  }
  if (removed.length > 0) {
    parts.push(`-${removed.length} local extra`);
  }
  return parts.join(" · ");
}

/** What importing settings does to the local files. Must match how the backend applies them. */
export function describeSettingsImport(item: DiffItem): string {
  const { added, modified, removed } = item.settings_diff;
  const files = (count: number) => `${count} local file${count === 1 ? "" : "s"}`;
  const parts = [item.settings_complete ? "Replace settings" : "Merge settings"];
  if (item.settings_unreadable) return [...parts, "Effect on local files unknown"].join(" · ");
  if (modified.length) parts.push(`${files(modified.length)} overwritten`);
  if (item.settings_complete && removed.length) parts.push(`${files(removed.length)} removed`);
  if (added.length) parts.push(`${added.length} added`);
  if (!item.settings_complete) parts.push("other local files kept");
  return parts.join(" · ");
}

/** The review line for one plugin, risky or not. Empty when nothing is selected. */
export function describeSelection(item: DiffItem, sel: PullSelection): string[] {
  const action = installAction(item);
  const target = action === "Install" || action === "Reinstall"
    ? `${action} v${item.remote_version}` : `${action} from v${item.local_version} to v${item.remote_version}`;
  return [
    sel.install_plugin && target + (item.requires_root ? " (root)" : ""),
    sel.import_settings && describeSettingsImport(item),
    sel.portable?.length && "Queue for Heroic Integration: " + sel.portable.map(k => HEROIC_LABELS[k]).join(", "),
    sel.uninstall_local && "Remove plugin · Keep its settings",
  ].filter((part): part is string => Boolean(part));
}

/** Negative when the source version is older than the local one, NaN when they can't be compared. */
function compareVersions(source: string, local: string): number {
  const [a, b] = [source, local].map(v => /^v?(\d+(?:\.\d+)*)$/.exec(v)?.[1].split(".").map(Number));
  if (!a || !b) return NaN;
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const difference = (a[i] ?? 0) - (b[i] ?? 0);
    if (difference) return difference;
  }
  return 0;
}

export function installAction({ status, local_version, remote_version }: DiffItem) {
  if (status === "missing_locally") return "Install";
  if (status !== "version_mismatch") return "Reinstall";
  const order = compareVersions(remote_version ?? "", local_version ?? "");
  return order < 0 ? "Downgrade" : order > 0 ? "Update" : "Switch";
}

/** One line that says how a plugin differs from this device. */
export function describeDiffItem(item: DiffItem): string {
  switch (item.status) {
    case "missing_locally":
      return `Not installed · v${item.remote_version}`;
    case "version_mismatch":
      return `${installAction(item)} from v${item.local_version} to v${item.remote_version}`;
    case "settings_differ":
      return item.heroic ? `Same version · v${item.local_version}` : `Settings differ · ${formatSettingsDiffDetails(item)}`;
    case "identical":
      return `Matches this device · v${item.local_version}`;
    case "local_only":
      return `Only on this device · v${item.local_version}`;
  }
}

export function backupFrequency({ automatic: prefs }: PluginStatus): string {
  if (!prefs.enabled) return "Off";
  if (prefs.trigger === "qam") return "On menu close";
  const interval = prefs.interval_hours === 24 ? "Daily" :
    prefs.interval_hours === 168 ? "Weekly" : `Every ${prefs.interval_hours}h`;
  return prefs.trigger === "both" ? `${interval} + menu close` : interval;
}

export function backupHealth(status: PluginStatus, now = Date.now()) {
  const linked = status.authenticated && status.repo_configured;
  const last = Date.parse(status.last_pushed_at) || 0;
  const checked = Math.max(last, status.last_checked * 1000 || 0);
  // Files left half-restored don't match the last backup either.
  const changed = (Date.parse(status.last_operation?.completed_at ?? "") || 0) > checked
    || status.failure?.outcome === "recovery";
  const attention = status.backup_failed || status.last_backup_warnings > 0;
  const message = status.backup_message;
  const importing = status.import_running;
  const running = !!importing || message === "Automatic backup in progress…";
  const waiting = message === "Waiting for external power.";
  const title = !linked ? (status.authenticated ? "Choose a private vault" : "Connect GitHub")
    : importing ? `${importing.operation === "restore" ? "Restoring" : "Importing"}… ${importing.percent}%`
    : running ? "Backing up…" : attention ? "Needs your attention"
    : waiting ? "Waiting for external power" : changed ? "Local files changed"
    : !last ? "Vault connected" : status.automatic.enabled ? "Up to date" : "Backed up";
  const lastBackup = last ? "Last backup " + formatRelativeTime(status.last_pushed_at, now) : "No backups yet";
  const detail = linked && checked > last && !changed && !attention && !waiting && !running && status.automatic.enabled
    ? "Checked " + formatRelativeTime(new Date(checked).toISOString(), now) : lastBackup;
  const warning = status.backup_failed ? message :
    status.last_backup_warnings ? "The last backup skipped some files. Review your selections." : "";
  // A paused automatic backup already explains the reset in its own warning.
  const reset = !status.config_reset || status.backup_review ? ""
    : "Saved settings were damaged, so Decky Sync started over and kept the old file. "
      + (linked ? "Before backing up, check" : "Choose your vault again, then check")
      + " Plugins to back up and Device name and folder in Settings.";
  return { title, detail, lastBackup, linked, attention, warning, reset, running, review: status.backup_review,
    healthy: linked && !!last && !attention && !running && !waiting && !changed };
}

/** What to confirm before a manual backup, or null to start at once. */
export function backupPrompt(status: PluginStatus, pluginsChosen: boolean) {
  // After a reset, only the lost exclusions need review. The first-backup prompt or the plugin list covers them.
  const review = status.backup_review && !status.config_reset;
  // Nothing uploaded to this folder yet, and the plugin list with its warning was skipped.
  const first = !status.last_pushed_at && !pluginsChosen;
  if (!review && !first) return null;
  return {
    title: review ? "Review before backing up" : "Back up plugins and settings?",
    confirm: review ? "Back Up Anyway" : "Back Up",
    description: [
      review && status.backup_message,
      review && status.missing_plugins.length > 0 && `Missing: ${status.missing_plugins.join(", ")}.`,
      first && status.config_reset && !status.excluded_plugins?.length && "Your plugin exclusions were reset, so every plugin is included.",
      first && SECRETS_WARNING,
      first && "To leave plugins out, use Settings → Plugins to back up.",
      review && "This replaces the latest backup in this device’s vault folder. You can still restore earlier versions from History.",
    ].filter(Boolean).join(" "),
  };
}

/** Name the import only when it made the snapshot Undo would restore. */
export function undoLabel({ undo }: Pick<PluginStatus, "undo">) {
  if (!undo?.import) return "Recover Previous Files";
  return undo.import.source_revision ? "Undo Last Restore" : "Undo Last Import";
}

export function undoSource({ undo }: Pick<PluginStatus, "undo">) {
  if (!undo) return "";
  const { saved_at, import: source } = undo;
  if (!source) return "Saved before an import · " + formatRelativeTime(saved_at);
  return [source.source_revision ? "Version " + source.source_revision.slice(0, 8)
    : source.source_display_name || source.source_device_id,
    source.completed_at && formatRelativeTime(source.completed_at)].filter(Boolean).join(" · ");
}

/** Lead with the state of the user's files, then give the reason. */
export function describeFailure({ operation, outcome, error }: OperationFailure) {
  const name = operation === "undo" ? "Undo" : operation === "restore" ? "Restore" : "Import";
  if (outcome === "recovery") {
    return { title: `${name} failed. Recovery needed`,
      detail: `Some files could not be put back. Keep the recovery folder named here. ${error}` };
  }
  return {
    title: outcome === "unchanged" ? `${name} stopped. No local files changed`
      : operation === "undo" ? "Undo failed. Your current files were kept"
      : `${name} failed. Your previous files were put back`,
    detail: error,
  };
}

/** The notification after a restart. It lists only what actually changed. */
export function describeReceipt(receipt: PullReceipt) {
  const list = (parts: (string | false | undefined)[]) => {
    const text = parts.filter(Boolean).join(", ");
    return text ? text[0].toUpperCase() + text.slice(1) : "No files changed";
  };
  const count = (verb: string, amount = 0, noun = "plugin") => amount > 0 && `${verb} ${plural(amount, noun)}`;
  if (receipt.action === "rollback") {
    return { title: "Decky Sync Undo Complete", body: list([
      count("restored", receipt.restored_plugins),
      count("restored settings for", receipt.restored_settings),
    ]) + "." };
  }
  const source = receipt.source_revision ? `backup ${receipt.source_revision.slice(0, 8)}`
    : receipt.source_display_name || receipt.source_device_id;
  return {
    title: `Decky Sync ${receipt.source_revision ? "Restore" : "Import"} Complete`,
    body: list([
      count("installed", receipt.installed_plugins?.length),
      count("imported settings for", receipt.imported_settings?.length),
      count("removed", receipt.uninstalled_plugins?.length),
      receipt.heroic_choices?.length ? "queued Heroic choices" : "",
    ]) + ` from ${source}.`,
  };
}

/** The vault folder a typed name becomes. Must match slugify_device_id in config.py. */
export function backupFolder(name: string): string {
  return name.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/-{2,}/g, "-").replace(/^-+|-+$/g, "")
    || "steamos-device";
}

export const errorText = (err: unknown, fallback = "Could not reach Decky Sync.") =>
  err instanceof Error && err.message ? err.message : fallback;
