export type StoreChannel = "stable" | "testing";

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
  source_display_name?: string;
  installed_plugins?: string[];
  imported_settings?: string[];
  uninstalled_plugins?: string[];
  restored_plugins?: number;
  restored_settings?: number;
  acknowledged: boolean;
}

export interface PluginStatus {
  device_id: string;
  display_name: string;
  hardware_product: string;
  steamos_version: string;
  decky_version: string;
  store_channel: StoreChannel;
  last_pushed_at: string;
  excluded_plugins: string[];
  device_specific_plugins: string[];
  last_synced_master_rev: number;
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
  rollback_available: boolean;
  pending_receipt: PullReceipt | null;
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
  folder_name: string;
  package_name: string;
  display_name: string;
  version: string;
  author: string;
  source_type: "store" | "sideloaded";
  store_channel: StoreChannel;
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

export interface DiffItem {
  folder_name: string;
  display_name: string;
  author: string;
  status: DiffStatus;
  source_type: "store" | "sideloaded";
  requires_root: boolean;
  hardware_sensitive: boolean;
  hardware_warning: boolean;
  device_specific?: boolean;
  can_install: boolean;
  local_version: string | null;
  remote_version: string | null;
  has_remote_settings: boolean;
  has_local_settings: boolean;
  settings_folder: string;
  settings_diff: SettingsDiffInfo;
  default_install_plugin: boolean;
  default_import_settings: boolean;
  default_uninstall_local: boolean;
}

export interface DeviceDiffResponse {
  ok: boolean;
  error?: string;
  is_master?: boolean;
  master?: {
    revision: number;
    updated_at: string;
    last_published_by_id: string;
    last_published_by_name: string;
    plugin_count: number;
  } | null;
  local_device?: DeviceManifest;
  remote_device?: DeviceManifest;
  hardware_mismatch?: boolean;
  counts?: Record<DiffStatus, number>;
  items?: DiffItem[];
}

export interface PullSelection {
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

export interface PhoneSetupStatus {
  active: boolean;
  status: "idle" | "waiting" | "completed" | "expired";
  url: string;
  lan_ip: string;
  port: number;
  expires_in: number;
  error: string;
  username: string;
  repo_full_name: string;
}

export interface MasterPublishLogEntry {
  revision: number;
  device_id: string;
  display_name: string;
  published_at: string;
  mode: string;
  published_count: number;
  removed_count: number;
  summary: string;
}

export interface MasterStatus {
  ok: boolean;
  error?: string;
  exists?: boolean;
  revision?: number;
  local_rev?: number;
  is_behind?: boolean;
  ahead_by?: number;
  updated_at?: string;
  last_published_by_id?: string;
  last_published_by_name?: string;
  plugin_count?: number;
  publish_log?: MasterPublishLogEntry[];
}

export interface PublishMasterResult {
  ok: boolean;
  behind?: boolean;
  error?: string;
  revision?: number;
  commit_sha?: string;
  uploaded_blobs?: number;
  reused_blobs?: number;
  published_count?: number;
  warnings?: PushWarning[];
  master_status?: MasterStatus;
  plugin_status?: PluginStatus;
}
