import React, { useCallback, useEffect, useState } from "react";
import {
  ButtonItem,
  ConfirmModal,
  DialogButton,
  Dropdown,
  ModalRoot,
  Navigation,
  PanelSection,
  PanelSectionRow,
  TextField,
  showModal,
} from "@decky/ui";
import {
  FaCloudDownloadAlt,
  FaCloudUploadAlt,
  FaEdit,
  FaGithub,
  FaHistory,
  FaLock,
  FaSignOutAlt,
  FaSync,
  FaUndo,
} from "react-icons/fa";
import {
  getStatus,
  listRemoteDevices,
  logout,
  PULL_WIZARD_ROUTE,
  pullWizardState,
  pushSnapshot,
  scanLocalPlugins,
  undoLastPull,
  updateDeviceConfig,
} from "../api";
import type {
  BackupVersion,
  DeviceManifest,
  PluginStatus,
  PushWarning,
} from "../types";
import { automaticBackupLabel, formatRelativeTime, remoteDeviceLabel } from "../utils/syncHelpers";
import { AutomaticBackupModal } from "./AutomaticBackupModal";
import { AuthModal } from "./AuthModal";
import { BackupHistoryModal } from "./BackupHistoryModal";
import { InlineSpinner } from "./InlineSpinner";
import { PushOptionsModal } from "./PushOptionsModal";

interface RenameDeviceModalProps {
  closeModal?: () => void;
  initialDisplayName: string;
  initialDeviceId: string;
  onSaved: (status: PluginStatus) => void;
}

const RenameDeviceModal: React.FC<RenameDeviceModalProps> = ({
  closeModal,
  initialDisplayName,
  initialDeviceId,
  onSaved,
}) => {
  const [displayName, setDisplayName] = useState(initialDisplayName);
  const [deviceId, setDeviceId] = useState(initialDeviceId);
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    setSaving(true);
    try {
      const next = await updateDeviceConfig({
        display_name: displayName,
        device_id: deviceId,
      });
      onSaved(next);
      closeModal?.();
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "400px" }}>
        <div style={{ fontSize: "18px", fontWeight: 700, marginBottom: "12px" }}>
          Edit Device Identity
        </div>
        <TextField
          label="Display Name"
          value={displayName}
          onChange={(e) => setDisplayName(e.target.value)}
        />
        <div style={{ marginTop: "10px", marginBottom: "14px" }}>
          <TextField
            label="Device Folder ID (devices/<id>/)"
            value={deviceId}
            onChange={(e) => setDeviceId(e.target.value)}
          />
        </div>
        <div style={{ display: "flex", gap: "8px" }}>
          <DialogButton onClick={handleSave} disabled={saving} style={{ flex: 1 }}>
            {saving ? "Saving..." : "Save"}
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>
            Cancel
          </DialogButton>
        </div>
      </div>
    </ModalRoot>
  );
};

export const QuickAccessPanel: React.FC<{ onStatus: (status: PluginStatus) => void }> = ({ onStatus }) => {
  const [status, setStatus] = useState<PluginStatus | null>(null);
  const [remoteDevices, setRemoteDevices] = useState<DeviceManifest[]>([]);
  const [selectedRemoteId, setSelectedRemoteId] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [backingUp, setBackingUp] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<string>("");
  const [error, setError] = useState<string>("");
  const [warnings, setWarnings] = useState<PushWarning[]>([]);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const nextStatus = await getStatus();
      setStatus(nextStatus);
      if (nextStatus.authenticated && nextStatus.repo_configured) {
        const remoteRes = await listRemoteDevices();
        if (!remoteRes.ok) {
          throw new Error(remoteRes.error || "Could not load devices from the vault.");
        }
        const others = remoteRes.devices.filter(
          (d) => d.device_id !== nextStatus.device_id
        );
        setRemoteDevices(others);
        setSelectedRemoteId((current) =>
          others.some((d) => d.device_id === current) ? current : others[0]?.device_id ?? ""
        );
      } else {
        setRemoteDevices([]);
        setSelectedRemoteId("");
      }
    } catch (err) {
      setRemoteDevices([]);
      setSelectedRemoteId("");
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (status) onStatus(status);
  }, [status, onStatus]);

  // Refresh only local status. Polling the remote device list would also contact GitHub.
  useEffect(() => {
    if (!status?.automatic.enabled) return;
    let active = true;
    const timer = window.setInterval(() => {
      getStatus().then((next) => { if (active) setStatus(next); }).catch(() => {});
    }, 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [status?.automatic.enabled]);

  const openAuthModal = () => {
    if (!status) return;
    showModal(
      <AuthModal
        initialStatus={status}
        onUpdated={(next) => {
          setStatus(next);
          refreshAll();
        }}
      />
    );
  };

  const openWizardFor = (sourceId: string, backup?: BackupVersion) => {
    pullWizardState.selectedRemoteDeviceId = sourceId;
    pullWizardState.backup = backup;
    // Navigate first: closing the menu first can hide the overlay in desktop Big Picture.
    Navigation.Navigate(PULL_WIZARD_ROUTE);
    Navigation.CloseSideMenus();
  };

  const executeDeviceBackup = async (excludedPlugins?: string[], includeHeroic = status?.include_heroic ?? false) => {
    setBackingUp(true);
    setError("");
    setFeedback("");
    setWarnings([]);
    try {
      const res = await pushSnapshot(excludedPlugins, includeHeroic);
      if (!res.ok) {
        setError(res.error || "Device backup failed.");
        return;
      }
      if (res.plugin_status) {
        setStatus(res.plugin_status);
      }
      setWarnings(res.warnings || []);
      setFeedback(
        `Backed up ${res.included_count ?? 0} plugins to devices/${status?.device_id}.`
      );
      await refreshAll();
    } catch (err) {
      setError(String(err));
    } finally {
      setBackingUp(false);
    }
  };

  const handleOpenDeviceBackupOptions = async () => {
    if (!status) return;
    setError("");
    try {
      const scanRes = await scanLocalPlugins();
      showModal(
        <PushOptionsModal
          plugins={scanRes.plugins}
          initialExcluded={status.excluded_plugins}
          initialHeroic={status.include_heroic}
          onPushSelected={executeDeviceBackup}
        />
      );
    } catch (err) {
      setError(String(err));
    }
  };

  const handleUndoImport = () => {
    showModal(
      <ConfirmModal
        strTitle="Undo Last Import or Restore?"
        strDescription="Restores overwritten plugins and settings from your offline local-rollback.tar.gz archive and restarts Decky Loader. Already applied Heroic matches and Steam collections stay in place."
        strOKButtonText="Restore & Restart"
        strCancelButtonText="Cancel"
        onOK={async () => {
          const res = await undoLastPull(true);
          if (!res.ok) {
            setError(res.error || "Rollback failed.");
          } else {
            setFeedback(res.restart_scheduled
              ? "Offline rollback applied. Restarting Decky Loader..."
              : "Offline rollback applied. Restart Decky Loader manually.");
          }
        }}
      />
    );
  };

  if (loading && !status) {
    return (
      <PanelSection title="Decky Sync">
        <PanelSectionRow>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", padding: "8px 0" }}>
            <InlineSpinner /> Loading Decky Sync...
          </div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  if (!status) {
    return (
      <PanelSection title="Decky Sync">
        <PanelSectionRow>
          <div style={{ color: "#f87171", fontSize: "12px" }}>
            Failed to reach Decky Sync backend.
          </div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  return (
    <>
      <PanelSection title="Device & Vault">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", lineHeight: 1.45, width: "100%" }}>
            <div style={{ fontSize: "14px", fontWeight: 700 }}>{status.display_name}</div>
            <div style={{ color: "#9ca3af" }}>
              Folder: <code>devices/{status.device_id}</code> · {status.hardware_product}
            </div>
            <div style={{ color: "#9ca3af" }}>
              Last Backup: <strong>{formatRelativeTime(status.last_pushed_at)}</strong>
            </div>
            {status.repo_configured && (
              <div
                style={{
                  marginTop: "4px",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "5px",
                  color: "#4ade80",
                }}
              >
                <FaLock size={10} /> {status.repo_owner}/{status.repo_name}
              </div>
            )}
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            description={
              status.authenticated && status.repo_configured
                ? undefined
                : "Scan a QR code with your phone or import a token—no typing needed."
            }
            onClick={openAuthModal}
          >
            <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
              <FaGithub />{" "}
              {status.authenticated && status.repo_configured
                ? "Manage GitHub Vault"
                : "Connect GitHub"}
            </div>
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      {error && (
        <PanelSection>
          <PanelSectionRow>
            <div style={{ color: "#fca5a5", fontSize: "12px", overflowWrap: "anywhere" }}>{error}</div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {feedback && (
        <PanelSection>
          <PanelSectionRow>
            <div style={{ color: "#86efac", fontSize: "12px" }}>{feedback}</div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {warnings.length > 0 && (
        <PanelSection title="Backup Warnings">
          <PanelSectionRow>
            <div style={{ color: "#fde68a", fontSize: "11px", lineHeight: 1.4 }}>
              {warnings.map((w) => (
                <div key={w.path}>{w.message}</div>
              ))}
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {status.authenticated && status.repo_configured && (
        <>
          <PanelSection title="Backup This Device">
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={backingUp}
                description={`Uploads this device's plugins and settings to devices/${status.device_id}/. ${status.include_heroic ? "Includes Heroic matches and collections." : "Use Choose Plugins to include Heroic library data."}`}
                onClick={() => executeDeviceBackup()}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaCloudUploadAlt />{" "}
                  {backingUp ? "Backing up..." : "Back Up Now"}
                </div>
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={backingUp}
                onClick={handleOpenDeviceBackupOptions}
              >
                Choose Plugins to Backup...
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                description={automaticBackupLabel(status)}
                onClick={() => showModal(
                  <AutomaticBackupModal status={status} onSaved={setStatus} />
                )}
              >
                Automatic Backups{status.automatic.enabled ? " · On" : ""}
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                description="Review and restore a backup from this device."
                onClick={() => showModal(
                  <BackupHistoryModal
                    deviceName={status.display_name}
                    onSelect={(backup) => openWizardFor(status.device_id, backup)}
                  />
                )}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaHistory /> Backup History
                </div>
              </ButtonItem>
            </PanelSectionRow>
          </PanelSection>

          <PanelSection title="Import From Another Device">
            {remoteDevices.length === 0 ? (
              <>
                <PanelSectionRow>
                  <div style={{ fontSize: "12px", color: "#9ca3af" }}>
                    {loading ? "Checking for backups..." : error ? "Device list unavailable." : "No other device folders found in this vault yet."}
                  </div>
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem layout="below" onClick={refreshAll}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaSync size={12} /> Refresh Devices
                    </div>
                  </ButtonItem>
                </PanelSectionRow>
              </>
            ) : (
              <>
                <PanelSectionRow>
                  <Dropdown
                    rgOptions={remoteDevices.map((d) => ({
                      data: d.device_id,
                      label: remoteDeviceLabel(d, remoteDevices),
                    }))}
                    selectedOption={selectedRemoteId}
                    onChange={(opt) => {
                      if (opt?.data) {
                        setSelectedRemoteId(String(opt.data));
                      }
                    }}
                  />
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem
                    layout="below"
                    disabled={!selectedRemoteId}
                    onClick={() => openWizardFor(selectedRemoteId)}
                  >
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaCloudDownloadAlt /> Review &amp; Import...
                    </div>
                  </ButtonItem>
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem layout="below" onClick={refreshAll}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaSync size={12} /> Refresh Devices
                    </div>
                  </ButtonItem>
                </PanelSectionRow>
              </>
            )}
          </PanelSection>
        </>
      )}

      <PanelSection title="Safety & Options">
        {status.rollback_available && (
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={handleUndoImport}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                <FaUndo /> Undo Last Import or Restore
              </div>
            </ButtonItem>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() =>
              showModal(
                <RenameDeviceModal
                  initialDisplayName={status.display_name}
                  initialDeviceId={status.device_id}
                  onSaved={(next) => {
                    setStatus(next);
                    refreshAll();
                  }}
                />
              )
            }
          >
            <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
              <FaEdit /> Rename Device Identity
            </div>
          </ButtonItem>
        </PanelSectionRow>

        {status.authenticated && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={async () => {
                const res = await logout();
                if (res.plugin_status) {
                  setStatus(res.plugin_status);
                  setRemoteDevices([]);
                  setSelectedRemoteId("");
                }
              }}
            >
              <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                <FaSignOutAlt /> Sign Out ({status.username})
              </div>
            </ButtonItem>
          </PanelSectionRow>
        )}
      </PanelSection>
    </>
  );
};
