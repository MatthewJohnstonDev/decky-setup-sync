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
  Spinner,
  TextField,
  ToggleField,
  showModal,
} from "@decky/ui";
import {
  FaCheckCircle,
  FaCloudDownloadAlt,
  FaCloudUploadAlt,
  FaEdit,
  FaExclamationTriangle,
  FaGithub,
  FaHistory,
  FaLock,
  FaSignOutAlt,
  FaSync,
  FaThumbtack,
  FaUndo,
} from "react-icons/fa";
import {
  getMasterStatus,
  getStatus,
  listRemoteDevices,
  logout,
  MASTER_SOURCE_ID,
  PULL_WIZARD_ROUTE,
  pullWizardState,
  publishToMaster,
  pushSnapshot,
  scanLocalPlugins,
  undoLastPull,
  updateDeviceConfig,
} from "../api";
import type {
  DeviceManifest,
  MasterStatus,
  PluginStatus,
  PushWarning,
} from "../types";
import { formatMasterStatusBadge, formatRelativeTime } from "../utils/syncHelpers";
import { AuthModal } from "./AuthModal";
import { DeviceSpecificModal } from "./DeviceSpecificModal";
import { PublishHistoryModal } from "./PublishHistoryModal";
import { PublishMasterModal } from "./PublishMasterModal";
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
            label="Vault Subfolder ID (devices/<id>/)"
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

export const QuickAccessPanel: React.FC = () => {
  const [status, setStatus] = useState<PluginStatus | null>(null);
  const [masterStatus, setMasterStatus] = useState<MasterStatus | null>(null);
  const [remoteDevices, setRemoteDevices] = useState<DeviceManifest[]>([]);
  const [selectedRemoteId, setSelectedRemoteId] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [pushing, setPushing] = useState<boolean>(false);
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
        const [masterRes, remoteRes] = await Promise.all([
          getMasterStatus(),
          listRemoteDevices(),
        ]);
        if (masterRes.ok) {
          setMasterStatus(masterRes);
        }
        if (remoteRes.ok) {
          const others = remoteRes.devices.filter(
            (d) => d.device_id !== nextStatus.device_id
          );
          setRemoteDevices(others);
          if (others.length > 0 && !selectedRemoteId) {
            setSelectedRemoteId(others[0].device_id);
          }
        }
      } else {
        setMasterStatus(null);
        setRemoteDevices([]);
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, [selectedRemoteId]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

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

  const openWizardFor = (sourceId: string) => {
    pullWizardState.selectedRemoteDeviceId = sourceId;
    Navigation.CloseSideMenus();
    Navigation.Navigate(PULL_WIZARD_ROUTE);
  };

  const executeDeviceBackup = async (excludedPlugins?: string[]) => {
    setPushing(true);
    setError("");
    setFeedback("");
    setWarnings([]);
    try {
      const res = await pushSnapshot(excludedPlugins);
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
      setPushing(false);
    }
  };

  const executePublishMaster = async (opts: {
    selectedFolders: string[];
    mode: "merge" | "replace";
    allowBehind: boolean;
    alsoBackupDevice: boolean;
  }) => {
    setPushing(true);
    setError("");
    setFeedback("");
    setWarnings([]);
    try {
      const res = await publishToMaster(
        opts.selectedFolders,
        null,
        opts.mode,
        opts.allowBehind,
        opts.alsoBackupDevice
      );
      if (!res.ok) {
        if (res.master_status) {
          setMasterStatus(res.master_status);
        }
        setError(res.error || "Publish to Master failed.");
        return;
      }
      if (res.plugin_status) {
        setStatus(res.plugin_status);
      }
      if (res.master_status) {
        setMasterStatus(res.master_status);
      }
      setWarnings(res.warnings || []);
      setFeedback(
        `Published ${res.published_count ?? 0} plugin(s) to Master Rev ${res.revision}.`
      );
      await refreshAll();
    } catch (err) {
      setError(String(err));
    } finally {
      setPushing(false);
    }
  };

  const handleOpenPublishMaster = async () => {
    if (!status) return;
    setError("");
    const [scanRes, liveMaster] = await Promise.all([
      scanLocalPlugins(),
      getMasterStatus(),
    ]);
    if (liveMaster.ok) {
      setMasterStatus(liveMaster);
    }
    const effectiveMaster = liveMaster.ok ? liveMaster : masterStatus;
    showModal(
      <PublishMasterModal
        plugins={scanRes.plugins}
        deviceSpecificPlugins={status.device_specific_plugins || []}
        excludedPlugins={status.excluded_plugins || []}
        masterStatus={effectiveMaster}
        onPullMasterFirst={() => openWizardFor(MASTER_SOURCE_ID)}
        onPublish={executePublishMaster}
      />
    );
  };

  const handleOpenDeviceSpecific = async () => {
    if (!status) return;
    const scanRes = await scanLocalPlugins();
    showModal(
      <DeviceSpecificModal
        plugins={scanRes.plugins}
        initialPinned={status.device_specific_plugins || []}
        onSaved={(next) => {
          setStatus(next);
          setFeedback(
            `Pinned ${next.device_specific_plugins.length} device-specific plugin(s).`
          );
        }}
      />
    );
  };

  const handleOpenDeviceBackupOptions = async () => {
    if (!status) return;
    const scanRes = await scanLocalPlugins();
    showModal(
      <PushOptionsModal
        plugins={scanRes.plugins}
        initialExcluded={status.excluded_plugins}
        onPushSelected={(excluded) => executeDeviceBackup(excluded)}
      />
    );
  };

  const handleUndoPull = () => {
    showModal(
      <ConfirmModal
        strTitle="Restore Pre-Pull Backup?"
        strDescription="Restores overwritten plugins and settings from your offline local-rollback.tar.gz archive and restarts Decky Loader."
        strOKButtonText="Restore & Restart"
        strCancelButtonText="Cancel"
        onOK={async () => {
          const res = await undoLastPull(true);
          if (!res.ok) {
            setError(res.error || "Rollback failed.");
          } else {
            setFeedback("Offline rollback applied; restarting Decky Loader...");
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
            <Spinner /> Loading Decky Sync...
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

  const masterBadge = formatMasterStatusBadge(masterStatus);
  const pinnedCount = status.device_specific_plugins?.length ?? 0;

  return (
    <>
      <PanelSection title="Device & Vault">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", lineHeight: 1.45, width: "100%" }}>
            <div style={{ fontSize: "14px", fontWeight: 700 }}>{status.display_name}</div>
            <div style={{ color: "#9ca3af" }}>
              ID: <code>{status.device_id}</code> · {status.hardware_product}
            </div>
            <div style={{ color: "#9ca3af" }}>
              Device Backup: <strong>{formatRelativeTime(status.last_pushed_at)}</strong>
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
                : "Quick Setup with Phone (QR)"}
            </div>
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      {error && (
        <PanelSection>
          <PanelSectionRow>
            <div style={{ color: "#fca5a5", fontSize: "12px" }}>{error}</div>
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
        <PanelSection title="Snapshot Warnings">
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
          <PanelSection title="Shared Master Sync">
            <PanelSectionRow>
              <div
                style={{
                  fontSize: "12px",
                  padding: "7px 9px",
                  borderRadius: "6px",
                  width: "100%",
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  background:
                    masterBadge.tone === "ahead"
                      ? "rgba(245, 158, 11, 0.16)"
                      : masterBadge.tone === "synced"
                      ? "rgba(74, 222, 128, 0.12)"
                      : "rgba(255, 255, 255, 0.05)",
                  color:
                    masterBadge.tone === "ahead"
                      ? "#fde68a"
                      : masterBadge.tone === "synced"
                      ? "#86efac"
                      : "#9ca3af",
                }}
              >
                {masterBadge.tone === "ahead" ? (
                  <FaExclamationTriangle size={12} style={{ flexShrink: 0 }} />
                ) : (
                  <FaCheckCircle size={12} style={{ flexShrink: 0 }} />
                )}
                <span>{masterBadge.text}</span>
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={pushing || !masterStatus?.exists}
                description={
                  masterBadge.tone === "ahead"
                    ? "Newer setup ready to review & import onto this device."
                    : "Compare Shared Master against this device."
                }
                onClick={() => openWizardFor(MASTER_SOURCE_ID)}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaCloudDownloadAlt /> Pull From Master
                </div>
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={pushing}
                description={
                  masterBadge.tone === "ahead"
                    ? "Master is ahead—checks before overwriting."
                    : "Share approved plugins & update this device's backup."
                }
                onClick={handleOpenPublishMaster}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaCloudUploadAlt />{" "}
                  {pushing ? "Publishing..." : "Publish to Master..."}
                </div>
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                onClick={() =>
                  showModal(<PublishHistoryModal masterStatus={masterStatus} />)
                }
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaHistory size={12} /> Publish Log ({masterStatus?.publish_log?.length ?? 0})
                </div>
              </ButtonItem>
            </PanelSectionRow>
          </PanelSection>

          <PanelSection title="Device Backup & Pins">
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                description="Keep plugins backed up here without sending or pulling via Master."
                onClick={handleOpenDeviceSpecific}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaThumbtack size={12} /> Device-Specific Plugins ({pinnedCount})
                </div>
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={pushing}
                description="Snapshots only into devices/<this-device>/."
                onClick={() => executeDeviceBackup()}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaCloudUploadAlt />{" "}
                  {pushing ? "Backing up..." : "Backup Device Only"}
                </div>
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={pushing}
                onClick={handleOpenDeviceBackupOptions}
              >
                Select Plugins for Device Backup...
              </ButtonItem>
            </PanelSectionRow>
          </PanelSection>

          <PanelSection title="Restore From Device Backup">
            {remoteDevices.length === 0 ? (
              <>
                <PanelSectionRow>
                  <div style={{ fontSize: "12px", color: "#9ca3af" }}>
                    No other per-device folders found yet.
                  </div>
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem layout="below" onClick={refreshAll}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaSync size={12} /> Refresh Status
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
                      label: `${d.display_name} (${d.plugin_count} plugins · ${formatRelativeTime(
                        d.last_pushed_at
                      )})`,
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
                      <FaCloudDownloadAlt /> Inspect Device Backup...
                    </div>
                  </ButtonItem>
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem layout="below" onClick={refreshAll}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaSync size={12} /> Refresh Status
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
            <ButtonItem layout="below" onClick={handleUndoPull}>
              <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                <FaUndo /> Undo Last Pull (Offline Rollback)
              </div>
            </ButtonItem>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <ToggleField
            label="Use Testing Store Catalog"
            description="Match plugins against testing.deckbrew.xyz instead of stable."
            checked={status.store_channel === "testing"}
            onChange={async (checked) => {
              const next = await updateDeviceConfig({
                store_channel: checked ? "testing" : "stable",
              });
              setStatus(next);
            }}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() =>
              showModal(
                <RenameDeviceModal
                  initialDisplayName={status.display_name}
                  initialDeviceId={status.device_id}
                  onSaved={(next) => setStatus(next)}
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
                  setMasterStatus(null);
                  setRemoteDevices([]);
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
