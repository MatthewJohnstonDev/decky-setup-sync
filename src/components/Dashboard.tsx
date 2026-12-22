import React, { useCallback, useEffect, useRef, useState } from "react";
import { DialogButton, Focusable, Tabs, type TabsProps } from "@decky/ui";
import { FiAlertTriangle } from "react-icons/fi";
import { dashboardState, historyState, listRemoteDevices } from "../api";
import type { DeviceManifest } from "../types";
import { backupHealth, describeFailure } from "../utils/syncHelpers";
import { HistoryTab } from "./HistoryTab";
import { HomeTab } from "./HomeTab";
import { InlineSpinner } from "./InlineSpinner";
import { SettingsTab } from "./SettingsTab";
import { Styles } from "./styles";
import { SyncProps, useSync } from "./useSync";

// Steam's tabs accept this, but @decky/ui does not declare it. B leaves the page instead of moving to the tab bar first.
const SteamTabs: React.FC<TabsProps & { cancelSkipTabHeader?: boolean }> = Tabs;

export const Dashboard: React.FC<SyncProps> = ({ session }) => {
  const { status, busy, error, warning, notice } = useSync(session);
  const [tab, setTab] = useState(dashboardState.tab);
  const [devices, setDevices] = useState<DeviceManifest[] | null>(null);
  const [loadingDevices, setLoadingDevices] = useState(false);
  const [devicesError, setDevicesError] = useState("");
  const [historyReloads, setHistoryReloads] = useState(0);
  const request = useRef(0);

  const linked = !!status && status.authenticated && status.repo_configured;
  // The list depends on the vault and on which folder is this device's own.
  const vault = linked ? [status.repo_owner, status.repo_name, status.device_id].join("/") : "";

  const loadDevices = useCallback(async () => {
    const id = ++request.current;
    // Keep the known list on screen during a refresh so the focused row stays put.
    setDevices(dashboardState.vault === vault ? dashboardState.devices : null);
    setDevicesError("");
    setLoadingDevices(!!vault);
    if (!vault) return;
    try {
      const result = await listRemoteDevices();
      if (id !== request.current) return;
      if (result.ok) {
        const others = result.devices.filter(d => d.device_id !== result.current_device_id);
        Object.assign(dashboardState, { vault, devices: others });
        setDevices(others);
      } else setDevicesError(result.error || "Could not load devices from the vault.");
    } catch {
      if (id === request.current) setDevicesError("Could not reach Decky Sync.");
    } finally {
      if (id === request.current) setLoadingDevices(false);
    }
  }, [vault]);

  useEffect(() => {
    // Signing out makes the backend forget which versions can be reviewed.
    if (status && !vault) historyState.vault = "";
  }, [vault, !status]);

  useEffect(() => {
    void loadDevices();
    return () => { request.current++; };
  }, [loadDevices]);

  if (!status) return <div className="dks"><Styles />
    <div className="dks-center">{error
      ? <>{error} <DialogButton className="dks-button" onClick={session.refresh}>Retry</DialogButton></>
      : <InlineSpinner />}</div>
  </div>;

  const health = backupHealth(status);
  const failure = status.failure && describeFailure(status.failure);
  const working = busy || (health.running ? health.title : "");
  const refreshHome = () => {
    void session.refresh();
    void loadDevices();
  };
  const refreshHistory = () => setHistoryReloads(count => count + 1);
  const refresh = !linked ? undefined : tab === "home" ? refreshHome : tab === "history" ? refreshHistory : undefined;
  const canBackUp = linked && !busy && !health.running;
  const showTab = (id: string) => {
    dashboardState.tab = id;
    setTab(id);
  };
  const page = (content: React.ReactNode) => <div className="dks-column dks-tab">
    {(error || warning || notice) && <div className={"dks-notice " + (error ? "is-error" : warning ? "is-warn" : "is-ok")} role="status">
      <span>{[notice, warning, error].filter(Boolean).join(" ")}</span>
    </div>}
    {failure && <div className="dks-notice is-error" role="status">
      <FiAlertTriangle size={22} />
      <span><strong>{failure.title}</strong><div>{failure.detail}</div></span>
      <DialogButton className="dks-button" disabled={!!busy} onClick={session.dismiss}>Dismiss</DialogButton>
    </div>}
    {content}
  </div>;

  return <div className="dks">
    <Styles />
    <Focusable
      style={{ position: "absolute", inset: "40px 0 48px" }}
      onSecondaryButton={canBackUp ? () => session.backup() : undefined}
      onSecondaryActionDescription={canBackUp ? (health.review ? "Review Backup" : "Back Up Now") : undefined}
      onOptionsButton={refresh}
      onOptionsActionDescription={refresh && "Refresh"}
    >
      <SteamTabs activeTab={tab} onShowTab={showTab} autoFocusContents cancelSkipTabHeader tabs={[
        { id: "home", title: "Home", content: page(<HomeTab session={session} status={status} busy={busy}
          devices={devices} devicesError={devicesError} loading={loadingDevices} onRefresh={loadDevices} />) },
        { id: "history", title: "History", content: page(<HistoryTab key={vault} vault={vault} reloads={historyReloads}
          status={status} working={working} onUndo={session.undo} />) },
        { id: "settings", title: "Settings", content: page(<SettingsTab session={session} status={status} working={working} />) },
      ]} />
    </Focusable>
  </div>;
};
