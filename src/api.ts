import { call } from "@decky/api";
import type {
  DeviceAuthPollResult,
  DeviceAuthStartResult,
  DeviceDiffResponse,
  DeviceManifest,
  GitHubPrivateRepo,
  MasterStatus,
  PhoneSetupStatus,
  PluginStatus,
  PublishMasterResult,
  PullProgress,
  PullSelection,
  PushResult,
  ScannedPlugin,
  StoreChannel,
} from "./types";

export const PULL_WIZARD_ROUTE = "/decky-sync/pull";
export const MASTER_SOURCE_ID = "__master__";

export const pullWizardState: {
  selectedRemoteDeviceId: string;
} = {
  selectedRemoteDeviceId: "",
};

export async function getStatus(): Promise<PluginStatus> {
  return call<[], PluginStatus>("get_status");
}

export async function updateDeviceConfig(updates: {
  device_id?: string;
  display_name?: string;
  store_channel?: StoreChannel;
  oauth_client_id?: string;
  excluded_plugins?: string[];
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

export async function pushSnapshot(excludedPlugins?: string[]): Promise<PushResult> {
  return call<[string[] | undefined], PushResult>("push_snapshot", excludedPlugins);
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

export async function computeDiff(remoteDeviceId: string): Promise<DeviceDiffResponse> {
  return call<[string], DeviceDiffResponse>("compute_diff", remoteDeviceId);
}

export async function startPull(
  remoteDeviceId: string,
  selections: PullSelection[],
  triggerRestart: boolean = true
): Promise<{ ok: boolean; started?: boolean; error?: string }> {
  return call<[string, PullSelection[], boolean], {
    ok: boolean;
    started?: boolean;
    error?: string;
  }>("start_pull", remoteDeviceId, selections, triggerRestart);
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

export async function startPhoneSetup(
  repoName: string = "decky-sync-vault"
): Promise<PhoneSetupStatus> {
  return call<[string], PhoneSetupStatus>("start_phone_setup", repoName);
}

export async function getPhoneSetupStatus(): Promise<PhoneSetupStatus> {
  return call<[], PhoneSetupStatus>("get_phone_setup_status");
}

export async function stopPhoneSetup(): Promise<{ ok: boolean }> {
  return call<[], { ok: boolean }>("stop_phone_setup");
}

export async function getMasterStatus(): Promise<MasterStatus> {
  return call<[], MasterStatus>("get_master_status");
}

export async function setDeviceSpecificPlugins(folders: string[]): Promise<{
  ok: boolean;
  plugin_status?: PluginStatus;
}> {
  return call<[string[]], { ok: boolean; plugin_status?: PluginStatus }>(
    "set_device_specific_plugins",
    folders
  );
}

export async function publishToMaster(
  selectedPlugins?: string[] | null,
  removeFromMaster?: string[] | null,
  mode: "merge" | "replace" = "merge",
  allowBehind: boolean = false,
  alsoBackupDevice: boolean = true
): Promise<PublishMasterResult> {
  return call<
    [string[] | null | undefined, string[] | null | undefined, string, boolean, boolean],
    PublishMasterResult
  >(
    "publish_to_master",
    selectedPlugins,
    removeFromMaster,
    mode,
    allowBehind,
    alsoBackupDevice
  );
}
