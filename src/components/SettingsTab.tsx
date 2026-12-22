import React from "react";
import { ConfirmModal, showModal } from "@decky/ui";
import { FaGithub } from "react-icons/fa";
import { FiLogOut, FiRepeat, FiSliders, FiTag } from "react-icons/fi";
import { logout, scanLocalPlugins } from "../api";
import type { PluginStatus } from "../types";
import { automaticBackupLabel, backupFrequency } from "../utils/syncHelpers";
import { AuthModal } from "./AuthModal";
import { AutomaticBackupModal } from "./AutomaticBackupModal";
import { Entry } from "./Entry";
import { PushOptionsModal } from "./PushOptionsModal";
import { RenameDeviceModal } from "./RenameDeviceModal";
import { TabHeading } from "./TabHeading";
import type { SyncProps } from "./useSync";

export const SettingsTab: React.FC<SyncProps & { status: PluginStatus; working: string }> = ({ session, status, working }) => {
  const busy = !!working;
  const linked = status.authenticated && status.repo_configured;
  const excluded = status.excluded_plugins.length;

  const choosePlugins = () => session.run("Checking installed plugins…", async () => {
    const { plugins } = await scanLocalPlugins();
    if (!plugins.length) throw Error("No installed plugins found. Open Plugins to back up to scan again.");
    showModal(<PushOptionsModal plugins={plugins} initialExcluded={status.excluded_plugins}
      initialHeroic={status.include_heroic} onSaved={session.save} onBackUp={session.backup} />);
  });
  const signOut = () => showModal(<ConfirmModal strTitle="Sign out of GitHub?"
    strDescription="This turns off automatic backups on this device. Backups in your vault stay there."
    strOKButtonText="Sign Out" strCancelButtonText="Cancel"
    onOK={() => session.run("Signing out…", async () => {
      const result = await logout();
      if (!result.ok || !result.plugin_status) throw Error("Could not sign out.");
      session.save(result.plugin_status);
    })} />);

  return <>
    <TabHeading title="Settings" working={working} />
    <div className="dks-list">
      {linked && <>
        <Entry icon={<FiSliders size={20} />} title="Plugins to back up" disabled={busy}
          detail={status.include_heroic
            ? "Includes Heroic matches and collections"
            : "Choose plugins and optional Heroic data"}
          end={excluded ? `${excluded} excluded` : "All plugins"} onClick={choosePlugins} />
        <Entry icon={<FiRepeat size={20} />} title="Automatic backups" disabled={busy}
          detail={status.automatic.enabled ? automaticBackupLabel(status) : "Back up on a schedule or when Quick Access closes"}
          end={backupFrequency(status)}
          onClick={() => showModal(<AutomaticBackupModal status={status} onSaved={session.save} />)} />
      </>}
      <Entry icon={<FaGithub size={20} />} title="GitHub vault" disabled={busy}
        detail={linked ? `${status.repo_owner}/${status.repo_name}` : "Back up to a private repository"}
        end={linked ? "Private" : status.authenticated ? "Choose" : "Connect"}
        onClick={() => showModal(<AuthModal initialStatus={status} onUpdated={session.save} />)} />
      <Entry icon={<FiTag size={20} />} title="Device name and folder" detail={`devices/${status.device_id}`}
        end={status.display_name} disabled={busy}
        onClick={() => showModal(<RenameDeviceModal initialDisplayName={status.display_name}
          initialDeviceId={status.device_id} onSaved={session.save} />)} />
      {status.authenticated && <Entry icon={<FiLogOut size={20} />} title="Sign out" detail={status.username}
        disabled={busy} onClick={signOut} />}
    </div>
  </>;
};
