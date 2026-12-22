import React, { useState } from "react";
import { DialogButton, Focusable, TextField } from "@decky/ui";
import { updateDeviceConfig } from "../api";
import type { PluginStatus } from "../types";
import { backupFolder, errorText } from "../utils/syncHelpers";
import { Modal } from "./Modal";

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
  const [editFolder, setEditFolder] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const folder = backupFolder(deviceId);
  const moved = folder !== initialDeviceId;

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      onSaved(await updateDeviceConfig({ display_name: displayName, ...(moved && { device_id: folder }) }));
      closeModal?.();
    } catch (err) {
      setError(errorText(err, "Could not save the device name."));
      setSaving(false);
    }
  };

  return (
    <Modal title="Device name and folder" closeModal={closeModal}
      help="Other devices show this name when you import from this one.">
      <div className="dks-field">
        <TextField label="Device name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
      </div>
      {editFolder ? <>
        <div className="dks-field">
          <TextField label="Backup folder" value={deviceId} onChange={(e) => setDeviceId(e.target.value)} />
        </div>
        <p className={moved ? "is-warn" : ""} role="status">
          {moved
            ? `Future backups go to devices/${folder}. Backups in devices/${initialDeviceId} stay in the vault and are listed as another device. Automatic backups turn off until you enable them again.`
            : `Backups go to devices/${folder}. Change it only if two devices share this folder.`}
        </p>
      </> : <DialogButton onClick={() => setEditFolder(true)}>Change Backup Folder…</DialogButton>}
      {error && <p className="is-error" role="alert">{error}</p>}
      <Focusable flow-children="row" className="dks-actions">
        <DialogButton className="is-primary" onClick={save} disabled={saving || !displayName.trim()}>
          {saving ? "Saving…" : moved ? "Save & Change Folder" : "Save"}
        </DialogButton>
        <DialogButton onClick={closeModal}>Cancel</DialogButton>
      </Focusable>
    </Modal>
  );
};
