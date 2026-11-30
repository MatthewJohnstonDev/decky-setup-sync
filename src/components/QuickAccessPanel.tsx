import React, { useCallback, useEffect, useState } from "react";
import {
  ButtonItem,
  ConfirmModal,
  Dropdown,
  ModalRoot,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Spinner,
  TextField,
  ToggleField,
  DialogButton,
  showModal,
} from "@decky/ui";
import {
  FaCloudDownloadAlt,
  FaCloudUploadAlt,
  FaEdit,
  FaGithub,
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
import type { DeviceManifest, PluginStatus, PushWarning } from "../types";
import { formatRelativeTime } from "../utils/syncHelpers";
import { AuthModal } from "./AuthModal";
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
        const remoteRes = await listRemoteDevices();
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
    if (!status) {
      return;
    }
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

  const executePush = async (excludedPlugins?: string[]) => {
    setPushing(true);
    setError("");
    setFeedback("");
    setWarnings([]);
    try {
      const res = await pushSnapshot(excludedPlugins);
      if (!res.ok) {
        setError(res.error || "Push failed.");
        return;
      }
      if (res.plugin_status) {
        setStatus(res.plugin_status);
      }
      setWarnings(res.warnings || []);
      setFeedback(
        `Pushed ${res.included_count ?? 0} plugins (${res.uploaded_blobs ?? 0} new blobs, ${
          res.reused_blobs ?? 0
        } unchanged).`
      );
      await refreshAll();
    } catch (err) {
      setError(String(err));
    } finally {
      setPushing(false);
    }
  };

  const handleOpenPushOptions = async () => {
    if (!status) {
      return;
    }
    const scanRes = await scanLocalPlugins();
    showModal(
      <PushOptionsModal
        plugins={scanRes.plugins}
        initialExcluded={status.excluded_plugins}
        onPushSelected={(excluded) => executePush(excluded)}
      />
    );
  };

  const handleOpenPullWizard = () => {
    if (!selectedRemoteId) {
      return;
    }
    pullWizardState.selectedRemoteDeviceId = selectedRemoteId;
    Navigation.CloseSideMenus();
    Navigation.Navigate(PULL_WIZARD_ROUTE);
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
              Last Push: <strong>{formatRelativeTime(status.last_pushed_at)}</strong>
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
          <PanelSection title="Backup (Push)">
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={pushing}
                onClick={() => executePush()}
              >
                <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FaCloudUploadAlt />{" "}
                  {pushing ? "Pushing Snapshot..." : "Push Current Setup"}
                </div>
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={pushing} onClick={handleOpenPushOptions}>
                Select Plugins to Push...
              </ButtonItem>
            </PanelSectionRow>
          </PanelSection>

          <PanelSection title="Sync From Another Device (Pull)">
            {remoteDevices.length === 0 ? (
              <>
                <PanelSectionRow>
                  <div style={{ fontSize: "12px", color: "#9ca3af" }}>
                    No other device snapshots found in your vault yet. Push from another
                    device first, then refresh.
                  </div>
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem layout="below" onClick={refreshAll}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaSync size={12} /> Refresh Device List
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
                    onClick={handleOpenPullWizard}
                  >
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaCloudDownloadAlt /> Open Diff &amp; Import Wizard
                    </div>
                  </ButtonItem>
                </PanelSectionRow>
                <PanelSectionRow>
                  <ButtonItem layout="below" onClick={refreshAll}>
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <FaSync size={12} /> Refresh Device List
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
