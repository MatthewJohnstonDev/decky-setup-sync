import React from "react";
import { DialogButton, showModal } from "@decky/ui";
import { FaGithub } from "react-icons/fa";
import { FiAlertTriangle, FiCheckCircle, FiClock, FiMonitor, FiPackage, FiSmartphone, FiUploadCloud } from "react-icons/fi";
import { openWizard } from "../api";
import type { DeviceManifest, PluginStatus } from "../types";
import { backupHealth, formatRelativeTime, isHandheld, nextCheckLabel, plural, remoteDeviceName } from "../utils/syncHelpers";
import { AuthModal } from "./AuthModal";
import { DeviceArt } from "./DeviceArt";
import { Entry } from "./Entry";
import { InlineSpinner } from "./InlineSpinner";
import type { SyncProps } from "./useSync";

interface Props extends SyncProps {
  status: PluginStatus;
  busy: string;
  /** Other devices in the vault, or null while they load. */
  devices: DeviceManifest[] | null;
  devicesError: string;
  loading: boolean;
  onRefresh: () => void;
}

export const HomeTab: React.FC<Props> = ({ session, status, busy, devices, devicesError, loading, onRefresh }) => {
  const health = backupHealth(status);
  const first = health.linked && !status.last_pushed_at;
  const Icon = health.attention ? FiAlertTriangle : health.healthy || first ? FiCheckCircle : FiClock;
  const tone = health.attention ? "is-warn" : health.healthy || (first && !busy) ? "is-ok" : "is-info";
  const next = status.automatic.enabled ? nextCheckLabel(status) : "Automatic backups off";
  const title = !health.linked ? "Set up Decky Sync"
    : health.review ? "Review before backing up"
    : status.backup_failed && status.last_pushed_at ? "Your last backup is safe" : status.display_name;

  const startFresh = first && !health.attention && <>
    <div className="dks-heading"><h2>Back up this device</h2></div>
    <Entry icon={<FiUploadCloud size={20} />} title="Create first backup" action="Back Up"
      detail="Save its plugins and settings as the first version" disabled={!!busy || health.running}
      onClick={() => session.backup()} />
  </>;
  const importList = <>
    <div className="dks-heading">
      <h2>Import from another device</h2>
      <small>{loading ? "Checking the vault for backups…" : "Compare plugins and settings before changing this device."}</small>
    </div>
    {devicesError && <div className="dks-notice">
      <span>{devicesError}</span>
      <DialogButton className="dks-button" onClick={onRefresh}>Retry</DialogButton>
    </div>}
    {!devices ? !devicesError && <div className="dks-line"><InlineSpinner /> Loading devices…</div>
    : !devices.length ? <div className="dks-empty">
      <FiMonitor size={34} />
      <span><strong>No other devices yet</strong><br />
        Connect Decky Sync to this vault on another device and back it up. Its setup will appear here.</span>
    </div>
    : <div className="dks-list">
      {devices.map((device) => <Entry key={device.device_id} title={remoteDeviceName(device, devices)}
        icon={isHandheld(device.hardware_product)
          ? <FiSmartphone size={22} style={{ transform: "rotate(90deg)" }} /> : <FiMonitor size={22} />}
        detail={`${plural(device.plugin_count)} · ${device.last_pushed_at
          ? "Backed up " + formatRelativeTime(device.last_pushed_at) : "Never backed up"}`}
        end="Compare" action="Compare" onClick={() => openWizard(device.device_id)} />)}
    </div>}
  </>;

  return <>
    <div className={"dks-hero" + (health.attention ? " is-attention" : "")}>
      <DeviceArt handheld={isHandheld(status.hardware_product)} />
      <strong className={"dks-line " + (busy ? "is-info" : tone)}>
        {busy || health.running ? <InlineSpinner /> : health.linked ? <Icon size={17} /> : <FaGithub size={17} />}
        <span className="dks-dots"><span>{busy || health.title}</span>
          {!busy && health.healthy && health.detail !== health.lastBackup && <span>{health.detail}</span>}</span>
      </strong>
      <h1>{title}</h1>
      <div className="dks-dots">
        {health.linked ? <>
          {status.last_backup_count !== null && <span>{plural(status.last_backup_count)}</span>}
          <span>{health.lastBackup}</span>
          {next && <span>{next}</span>}
        </> : <span>Back up plugins and settings to a private GitHub vault, or import a setup from another device.</span>}
      </div>
      {health.linked && !first && !health.attention && (
        <div className="dks-actions" style={{ marginTop: "6px" }}>
          <DialogButton className={"dks-button" + (!health.healthy ? " is-primary" : "")}
            disabled={!!busy || health.running} onClick={() => session.backup()}>
            <FiUploadCloud size={16} /> Back Up Now
          </DialogButton>
        </div>
      )}
    </div>

    {health.reset && <div className="dks-notice" style={{ marginTop: "16px" }}>
      <FiAlertTriangle size={22} /><span>{health.reset}</span>
    </div>}

    {!health.linked ? <>
      <div className="dks-heading">
        <h2>Start with GitHub</h2>
        <small>Choose an existing vault or create a private one for your plugins and settings.</small>
      </div>
      <DialogButton className="dks-button is-primary"
        onClick={() => showModal(<AuthModal initialStatus={status} onUpdated={session.save} />)}>
        <FaGithub size={17} /> {status.authenticated ? "Choose a Private Vault" : "Connect GitHub"}
      </DialogButton>
    </> : <>
      {health.attention && <>
        <div className="dks-heading">
          <h2>{status.missing_plugins.length ? "Missing from this device" : "Needs your attention"}</h2>
          {health.review && <small>Automatic backups wait until you review this change.</small>}
        </div>
        <div className="dks-notice">
          {status.missing_plugins.length ? <FiPackage size={22} /> : <FiAlertTriangle size={22} />}
          <span>{status.missing_plugins.length > 0 && <strong>{status.missing_plugins.join(", ")}</strong>}
            <div>{health.warning}</div></span>
          <DialogButton className="dks-button" disabled={!!busy || health.running} onClick={() => session.backup()}>
            {health.review ? "Review Backup" : "Retry Backup"}
          </DialogButton>
        </div>
      </>}
      {/* The order depends on the list, so wait for it instead of moving a focused row. */}
      {!devices && !devicesError ? importList : devices?.length === 0 ? <>{startFresh}{importList}</> : <>{importList}{startFresh}</>}
    </>}
  </>;
};
