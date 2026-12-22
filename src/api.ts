import { call } from "@decky/api";
import { Navigation } from "@decky/ui";
import type {
  BackupHistoryPage,
  BackupVersion,
  DeviceAuthPollResult,
  DeviceAuthStartResult,
  DeviceDiffResponse,
  DeviceManifest,
  GitHubPrivateRepo,
  OperationFailure,
  PluginStatus,
  PullProgress,
  PullSelection,
  PushResult,
  ScannedPlugin,
} from "./types";

export const DASHBOARD_ROUTE = "/decky-sync/dashboard";
export const PULL_WIZARD_ROUTE = "/decky-sync/pull";

export const pullWizardState: {
  selectedRemoteDeviceId: string;
  backup?: BackupVersion;
  /** The wizard is showing an import, so its outcome needs no notification. */
  applying?: boolean;
} = {
  selectedRemoteDeviceId: "",
};

// Steam unmounts the dashboard while the wizard is open. Remember where to return.
export const dashboardState = { tab: "home", vault: "", devices: null as DeviceManifest[] | null };

/** Loaded History pages, kept while the wizard is open so the user returns to the same version. */
export const historyState = {
  vault: "", lastPushed: "", pages: [] as BackupHistoryPage[], index: 0, focus: { row: "", control: 0 },
};

export function openWizard(deviceId: string, backup?: BackupVersion) {
  pullWizardState.selectedRemoteDeviceId = deviceId;
  pullWizardState.backup = backup;
  Navigation.Navigate(PULL_WIZARD_ROUTE);
}

export async function getStatus(): Promise<PluginStatus> {
  return call<[], PluginStatus>("get_status");
}

export async function quickAccessClosed(): Promise<void> {
  return call<[]>("quick_access_closed");
}

export async function updateDeviceConfig(updates: {
  device_id?: string;
  display_name?: string;
  oauth_client_id?: string;
  excluded_plugins?: string[];
  include_heroic?: boolean;
  automatic?: PluginStatus["automatic"];
}): Promise<PluginStatus> {
  return call<[typeof updates], PluginStatus>("update_device_config", updates);
}

export async function startDeviceAuth(clientId: string = ""): Promise<DeviceAuthStartResult> {
  return call<[string], DeviceAuthStartResult>("start_device_auth", clientId);
}

export async function pollDeviceAuth(
  clientId: string,
  deviceCode: string
): Promise<DeviceAuthPollResult> {
  return call<[string, string], DeviceAuthPollResult>("poll_device_auth", clientId, deviceCode);
}

export async function savePatAuth(token: string): Promise<{
  ok: boolean;
  error?: string;
  username?: string;
  plugin_status?: PluginStatus;
}> {
  return call<[string], {
    ok: boolean;
    error?: string;
    username?: string;
    plugin_status?: PluginStatus;
  }>("save_pat_auth", token);
}

export async function logout(): Promise<{ ok: boolean; plugin_status?: PluginStatus }> {
  return call<[], { ok: boolean; plugin_status?: PluginStatus }>("logout");
}

export async function listPrivateRepos(): Promise<{
  ok: boolean;
  error?: string;
  repos: GitHubPrivateRepo[];
}> {
  return call<[], { ok: boolean; error?: string; repos: GitHubPrivateRepo[] }>(
    "list_private_repos"
  );
}

export async function setupRepository(
  repoName: string,
  owner: string = "",
  createIfMissing: boolean = true
): Promise<{
  ok: boolean;
  error?: string;
  repo?: {
    owner: string;
    name: string;
    default_branch: string;
    private: boolean;
    created: boolean;
    html_url: string;
  };
  plugin_status?: PluginStatus;
}> {
  return call<[string, string, boolean], {
    ok: boolean;
    error?: string;
    repo?: {
      owner: string;
      name: string;
      default_branch: string;
      private: boolean;
      created: boolean;
      html_url: string;
    };
    plugin_status?: PluginStatus;
  }>("setup_repository", repoName, owner, createIfMissing);
}

export async function scanLocalPlugins(): Promise<{
  ok: boolean;
  device: DeviceManifest;
  plugins: ScannedPlugin[];
}> {
  return call<[], { ok: boolean; device: DeviceManifest; plugins: ScannedPlugin[] }>(
    "scan_local_plugins"
  );
}

function heroicBridge() {
  return (window as Window & {
    __HEROIC_INTEGRATION__?: { exportForDeckySync?: () => Promise<unknown> }
  }).__HEROIC_INTEGRATION__;
}

export function canExportHeroic() {
  return typeof heroicBridge()?.exportForDeckySync === "function";
}

export async function submitAutomaticHeroic(requestId: string): Promise<void> {
  let data: unknown = null;
  try {
    data = await heroicBridge()?.exportForDeckySync?.() ?? null;
  } catch {
    // A missing or failed export must leave the existing snapshot intact.
  }
  return call<[string, unknown]>("submit_heroic_export", requestId, data);
}

export async function pushSnapshot(excludedPlugins?: string[], includeHeroic = false): Promise<PushResult> {
  const data = includeHeroic ? await heroicBridge()?.exportForDeckySync?.() : null;
  if (includeHeroic && !data) throw Error("Heroic Integration is unavailable. Reload it and try again.");
  return call<[string[] | undefined, unknown], PushResult>("push_snapshot", excludedPlugins, data);
}

export async function listRemoteDevices(): Promise<{
  ok: boolean;
  error?: string;
  devices: DeviceManifest[];
  current_device_id?: string;
}> {
  return call<[], {
    ok: boolean;
    error?: string;
    devices: DeviceManifest[];
    current_device_id?: string;
  }>("list_remote_devices");
}

export async function listBackupHistory(cursor: string | null): Promise<BackupHistoryPage> {
  return call<[string | null], BackupHistoryPage>("list_backup_history", cursor);
}

export async function computeDiff(remoteDeviceId: string, revision?: string): Promise<DeviceDiffResponse> {
  // A missing provider or incomplete Steam scan must not block other plugins.
  const local = await heroicBridge()?.exportForDeckySync?.().catch(() => null);
  return call<[string, unknown, string | null], DeviceDiffResponse>(
    "compute_diff", remoteDeviceId, local ?? null, revision ?? null
  );
}

export async function startPull(
  remoteDeviceId: string,
  selections: PullSelection[],
  triggerRestart: boolean = true,
  revision?: string
): Promise<{ ok: boolean; started?: boolean; error?: string }> {
  return call<[string, PullSelection[], boolean, string | null], {
    ok: boolean;
    started?: boolean;
    error?: string;
  }>("start_pull", remoteDeviceId, selections, triggerRestart, revision ?? null);
}

export async function getPullProgress(): Promise<PullProgress> {
  return call<[], PullProgress>("get_pull_progress");
}

export async function undoLastPull(
  triggerRestart: boolean = true
): Promise<{ ok: boolean; error?: string; restart_scheduled?: boolean }> {
  return call<[boolean], { ok: boolean; error?: string; restart_scheduled?: boolean }>(
    "undo_last_pull",
    triggerRestart
  );
}

export async function dismissFailure(outcome: OperationFailure["outcome"]): Promise<PluginStatus> {
  return call<[string], PluginStatus>("dismiss_failure", outcome);
}

export async function acknowledgePullReceipt(): Promise<{ ok: boolean }> {
  return call<[], { ok: boolean }>("acknowledge_pull_receipt");
}

export async function quickConnectPat(
  token: string,
  repoName: string = "decky-sync-vault"
): Promise<{
  ok: boolean;
  error?: string;
  username?: string;
  repo?: {
    owner: string;
    name: string;
    default_branch: string;
    private: boolean;
    created: boolean;
    html_url: string;
  };
  plugin_status?: PluginStatus;
}> {
  return call<[string, string], {
    ok: boolean;
    error?: string;
    username?: string;
    repo?: {
      owner: string;
      name: string;
      default_branch: string;
      private: boolean;
      created: boolean;
      html_url: string;
    };
    plugin_status?: PluginStatus;
  }>("quick_connect_pat", token, repoName);
}

export async function importTokenFromFile(
  filePath: string = "",
  repoName: string = "decky-sync-vault"
): Promise<{
  ok: boolean;
  error?: string;
  username?: string;
  imported_from?: string;
  plugin_status?: PluginStatus;
}> {
  return call<[string, string], {
    ok: boolean;
    error?: string;
    username?: string;
    imported_from?: string;
    plugin_status?: PluginStatus;
  }>("import_token_from_file", filePath, repoName);
}
