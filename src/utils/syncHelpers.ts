import type { BackupVersion, DeviceManifest, DiffItem, DiffStatus, HeroicChoice, PluginStatus, PullSelection } from "../types";

export const HEROIC_LABELS: Record<HeroicChoice, string> = {
  manual: "Manual Steam matches",
  auto: "Automatic Steam matches",
  manual_unmatched: "No Steam match choices",
  preferences: "Sync exclusions and allowances",
  collections: "Steam collections",
  favorite: "Favorites",
  hidden: "Hidden games",
};

export const DIFF_GROUP_ORDER: DiffStatus[] = [
  "missing_locally",
  "version_mismatch",
  "settings_differ",
  "local_only",
  "identical",
];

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
  if (status.next_check === null) {
    return [status.backup_message, "Next check when Quick Access closes"].filter(Boolean).join(" ");
  }
  const minutes = Math.ceil((status.next_check * 1000 - nowMs) / 60000);
  if (minutes <= 0) return status.backup_message || "Backup pending";
  const hours = Math.floor(minutes / 60);
  const time = [hours && `${hours}h`, minutes % 60 && `${minutes % 60}m`].filter(Boolean).join(" ");
  const next = status.automatic.trigger === "both" ? `On Quick Access close or in ${time}` : `Next check in ${time}`;
  return [status.backup_message, next].filter(Boolean).join(" ");
}

export function remoteDeviceLabel(device: DeviceManifest, devices: DeviceManifest[]): string {
  const duplicate = devices.some(
    (other) => other.device_id !== device.device_id && other.display_name === device.display_name
  );
  const name = duplicate ? device.device_id : device.display_name;
  return `${name} (${device.plugin_count} plugins · ${formatRelativeTime(device.last_pushed_at)})`;
}

export function getStatusLabel(status: DiffStatus): string {
  switch (status) {
    case "missing_locally":
      return "Missing Locally";
    case "version_mismatch":
      return "Version Mismatch";
    case "settings_differ":
      return "Settings Differ";
    case "local_only":
      return "Local Only";
    case "identical":
      return "Identical";
  }
}

export function getStatusColor(status: DiffStatus): string {
  switch (status) {
    case "missing_locally":
      return "#66c0f4";
    case "version_mismatch":
      return "#f59e0b";
    case "settings_differ":
      return "#38bdf8";
    case "local_only":
      return "#a78bfa";
    case "identical":
      return "#4ade80";
  }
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
  if (installCount > 0) {
    parts.push(`Install/update ${installCount} plugin${installCount === 1 ? "" : "s"}`);
  }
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
  const summaryText =
    parts.length > 0 ? parts.join(", ") + "." : "No changes selected.";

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
