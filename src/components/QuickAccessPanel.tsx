import React from "react";
import { ButtonItem, Navigation, PanelSection, PanelSectionRow } from "@decky/ui";
import { FiAlertTriangle, FiCheckCircle, FiClock, FiMaximize, FiRepeat, FiRotateCcw, FiUploadCloud } from "react-icons/fi";
import { DASHBOARD_ROUTE, dashboardState } from "../api";
import { backupFrequency, backupHealth, describeFailure, undoLabel, undoSource } from "../utils/syncHelpers";
import { InlineSpinner } from "./InlineSpinner";
import { SyncProps, useSync } from "./useSync";

const line: React.CSSProperties = { display: "flex", alignItems: "center", gap: "6px" };
const label: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: "7px" };

export const QuickAccessPanel: React.FC<SyncProps> = ({ session }) => {
  const { status, busy, error, warning, notice } = useSync(session);
  if (!status) return <PanelSection><PanelSectionRow>
    {error ? <ButtonItem onClick={session.refresh} description={error}>Retry</ButtonItem> : <InlineSpinner />}
  </PanelSectionRow></PanelSection>;
  const health = backupHealth(status);
  const failure = status.failure && describeFailure(status.failure);
  const open = () => {
    dashboardState.tab = "home";
    // Navigation must happen before closing the overlay in desktop Big Picture.
    Navigation.Navigate(DASHBOARD_ROUTE);
    Navigation.CloseSideMenus();
  };
  return <>
    <PanelSection title="This device">
      <PanelSectionRow>
        <div style={{ width: "100%", overflowWrap: "anywhere", fontSize: "14px", lineHeight: 1.65, color: "#c5d8e8" }}>
          <div style={{ fontSize: "18px", fontWeight: 700, color: "white", marginBottom: "8px" }}>{status.display_name}</div>
          <strong style={{ ...line, color: health.attention ? "#ffcf7c" : health.healthy ? "#74ebbb" : "#b7e3ff" }}>
            {busy || health.running ? <InlineSpinner /> : health.attention ? <FiAlertTriangle /> : health.healthy && <FiCheckCircle />}
            <span>{busy || health.title}</span>
          </strong>
          {health.linked ? <>
            <div style={line}><FiClock /><span>{health.lastBackup}{health.detail !== health.lastBackup && " · " + health.detail}</span></div>
            <div style={line}><FiRepeat /><span>Automatic backups · {backupFrequency(status)}</span></div>
          </> : <div>Save plugins and settings in a private GitHub vault.</div>}
          {health.warning && <div style={{ color: "#ffcf7c" }}>{health.warning}</div>}
          {health.reset && <div style={{ color: "#ffcf7c" }}>{health.reset}</div>}
          {notice && <div>{notice}</div>}
          {warning && <div style={{ color: "#ffcf7c" }}>{warning}</div>}
          {error && <div style={{ color: "#ffadad" }}>{error}</div>}
          {failure && <div style={{ color: "#ffadad" }}><strong>{failure.title}.</strong> {failure.detail}</div>}
        </div>
      </PanelSectionRow>
      {failure && <PanelSectionRow>
        <ButtonItem layout="below" disabled={!!busy} onClick={session.dismiss}>Dismiss</ButtonItem>
      </PanelSectionRow>}
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={open}>
          <span style={label}>
            <FiMaximize /> {!health.linked ? "Set Up Decky Sync" : health.review ? "Review Backup" : "Open Decky Sync"}
          </span>
        </ButtonItem>
      </PanelSectionRow>
      {health.linked && !health.review && <PanelSectionRow>
        <ButtonItem layout="below" disabled={!!busy || health.running} onClick={() => session.backup()}>
          <span style={label}>
            <FiUploadCloud /> {health.attention ? "Retry Backup" : "Back Up Now"}
          </span>
        </ButtonItem>
      </PanelSectionRow>}
    </PanelSection>
    {status.rollback_available && <PanelSection><PanelSectionRow>
      <ButtonItem layout="below" description={undoSource(status)} onClick={session.undo} disabled={!!busy || health.running}>
        <span style={label}><FiRotateCcw /> {undoLabel(status)}</span>
      </ButtonItem>
    </PanelSectionRow></PanelSection>}
  </>;
};
