import React, { useState } from "react";
import { DialogButton, Focusable, ModalRoot, TextField } from "@decky/ui";
import { updateDeviceConfig } from "../api";
import type { PluginStatus } from "../types";

interface RenameDeviceModalProps {
  closeModal?: () => void;
  initialDisplayName: string;
  initialDeviceId: string;
  onSaved: (status: PluginStatus) => void;
}

export const RenameDeviceModal: React.FC<RenameDeviceModalProps> = ({
  closeModal,
  initialDisplayName,
  initialDeviceId,
  onSaved,
}) => {
  const [displayName, setDisplayName] = useState(initialDisplayName);
  const [deviceId, setDeviceId] = useState(initialDeviceId);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const handleSave = async () => {
    setSaving(true);
    setError("");
    try {
      const next = await updateDeviceConfig({
        display_name: displayName,
        device_id: deviceId,
      });
      onSaved(next);
      closeModal?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save device identity.");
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
        {error && (
          <div style={{ color: "#fca5a5", fontSize: "13px", marginBottom: "10px" }}>
            {error}
          </div>
        )}
        <Focusable flow-children="row" style={{ display: "flex", gap: "8px" }}>
          <DialogButton onClick={handleSave} disabled={saving} style={{ flex: 1 }}>
            {saving ? "Saving..." : "Save"}
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>
            Cancel
          </DialogButton>
        </Focusable>
      </div>
    </ModalRoot>
  );
};
