export type DiffStatus =
  | "missing_locally"
  | "version_mismatch"
  | "settings_differ"
  | "identical"
  | "local_only";

export interface PullReceipt {
  completed_at: string;
  action: "pull" | "rollback";
  source_device_id: string;
  source_revision?: string | null;
  source_display_name?: string;
  installed_plugins?: string[];
  heroic_choices?: string[];
  imported_settings?: string[];
  uninstalled_plugins?: string[];
  restored_plugins?: number;
  restored_settings?: number;
  acknowledged: boolean;
}

export interface AutomaticBackupSettings {
  trigger: "schedule" | "qam" | "both";
  enabled: boolean;
  interval_hours: number;
  power_only: boolean;
  changes_only: boolean;
  notify_success: boolean;
  notify_failure: boolean;
}

/** A failed import, restore or Undo. Kept until the user dismisses it or starts another. */
export interface OperationFailure {
  operation: "import" | "restore" | "undo";
  /** What happened to the local files. */
  outcome: "unchanged" | "restored" | "recovery";
  error: string;
  /** The comparison is out of date, so going back to the review can't succeed. */
  stale: boolean;
}

export type LastOperation = Pick<PullReceipt,
  "action" | "completed_at" | "source_device_id" | "source_display_name" | "source_revision">;

export interface PluginStatus {
  automatic: AutomaticBackupSettings;
  next_check: number | null;
  /** Saved settings were damaged and replaced. Stays true until the next successful backup. */
  config_reset: boolean;
  backup_message: string;
  backup_failed: boolean;
  backup_review: boolean;
  missing_plugins: string[];
  last_checked: number;
  last_backup_count: number | null;
  last_backup_warnings: number;
  last_operation: LastOperation | null;
  import_running: { operation: "import" | "restore"; percent: number } | null;
  failure: OperationFailure | null;
  device_id: string;
  display_name: string;
  hardware_product: string;
  steamos_version: string;
  decky_version: string;
  last_pushed_at: string;
  excluded_plugins: string[];
  include_heroic: boolean;
  authenticated: boolean;
  username: string;
  auth_mode: string;
  repo_owner: string;
  repo_name: string;
  repo_branch: string;
  repo_private_verified: boolean;
  repo_configured: boolean;
  oauth_client_id: string;
  has_default_client_id: boolean;
  downloads_dir: string;
  rollback_available: boolean;
  /** The files Undo would restore. `import` is null when no finished import made that snapshot. */
  undo: { saved_at: string; import: LastOperation | null } | null;
  pending_receipt: PullReceipt | null;
}

export interface BackupVersion {
  revision: string;
  date: string;
}

export interface BackupHistoryPage {
  ok: boolean;
  error?: string;
  versions: BackupVersion[];
  next_cursor?: string | null;
}

export interface DeviceManifest {
  device_id: string;
  display_name: string;
  hardware_product: string;
  steamos_version: string;
  decky_version: string;
  last_pushed_at: string;
  plugin_count: number;
}

export interface ScannedPlugin {
  heroic?: boolean;
  folder_name: string;
  package_name: string;
  display_name: string;
  version: string;
  author: string;
  source_type: "store" | "sideloaded";
  store_channel: "stable";
  upstream_repo: string;
  download_url: string;
  sha256: string;
  requires_root: boolean;
  hardware_sensitive: boolean;
  settings_folder: string;
  has_settings: boolean;
  settings_hashes: Record<string, string>;
}

export interface GitHubPrivateRepo {
  owner: string;
  name: string;
  full_name: string;
  default_branch: string;
  private: boolean;
  html_url: string;
}

export interface DeviceAuthStartResult {
  ok: boolean;
  error?: string;
  device_code?: string;
  user_code?: string;
  verification_uri?: string;
  expires_in?: number;
  interval?: number;
}

export interface DeviceAuthPollResult {
  ok: boolean;
  status: "pending" | "slow_down" | "authorized" | "expired" | "denied" | "error";
  interval?: number;
  message?: string;
  error?: string;
  username?: string;
  plugin_status?: PluginStatus;
}

export interface SettingsDiffInfo {
  differs: boolean;
  added: string[];
  modified: string[];
  removed: string[];
  remote_file_count: number;
  local_file_count: number;
}

export type HeroicChoice = "manual" | "auto" | "manual_unmatched" | "preferences" | "collections" | "favorite" | "hidden";

export interface DiffItem {
  heroic?: boolean;
  portable_counts?: Partial<Record<HeroicChoice, number>>;
  portable_defaults?: HeroicChoice[];
  folder_name: string;
  display_name: string;
  author: string;
  status: DiffStatus;
  source_type: "store" | "sideloaded";
  requires_root: boolean;
  hardware_sensitive: boolean;
  hardware_warning: boolean;
  can_install: boolean;
  local_version: string | null;
  remote_version: string | null;
  has_remote_settings: boolean;
  has_local_settings: boolean;
  settings_folder: string;
  settings_diff: SettingsDiffInfo;
  /** A complete backup replaces the local folder. Otherwise the import merges into it. */
  settings_complete?: boolean;
  /** The local folder exists but can't be compared. */
  settings_unreadable?: boolean;
  default_install_plugin: boolean;
  default_import_settings: boolean;
  default_uninstall_local: boolean;
}

export interface DeviceDiffResponse {
  ok: boolean;
  error?: string;
  local_device?: DeviceManifest;
  remote_device?: DeviceManifest;
  hardware_mismatch?: boolean;
  counts?: Record<DiffStatus, number>;
  items?: DiffItem[];
}

export interface PullSelection {
  portable?: HeroicChoice[];
  folder_name: string;
  install_plugin: boolean;
  import_settings: boolean;
  uninstall_local: boolean;
}

export interface PullProgress {
  status: "idle" | "running" | "completed" | "failed";
  phase: string;
  current: number;
  total: number;
  percent: number;
  current_item: string;
  message: string;
  error: string;
  restart_scheduled: boolean;
  receipt?: PullReceipt;
  failure?: OperationFailure;
}

export interface PushWarning {
  plugin: string;
  type: string;
  path: string;
  size_bytes: number;
  limit_bytes: number;
  message: string;
}

export interface PushResult {
  ok: boolean;
  error?: string;
  commit_sha?: string;
  uploaded_blobs?: number;
  reused_blobs?: number;
  included_count?: number;
  excluded_count?: number;
  warnings?: PushWarning[];
  last_pushed_at?: string;
  plugin_status?: PluginStatus;
}
