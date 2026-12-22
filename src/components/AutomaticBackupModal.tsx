import React, { useState } from "react";
import { DialogButton, DialogCheckbox, Dropdown, Focusable } from "@decky/ui";
import { updateDeviceConfig } from "../api";
import type { PluginStatus } from "../types";
import { errorText } from "../utils/syncHelpers";
import { Modal } from "./Modal";

const triggers = [
  { data: "schedule", label: "On a schedule" },
  { data: "qam", label: "Quick Access closes" },
  { data: "both", label: "Schedule and Quick Access" },
] as const;

const intervals = [
  { data: 6, label: "Every 6 hours" },
  { data: 12, label: "Every 12 hours" },
  { data: 24, label: "Daily" },
  { data: 168, label: "Weekly" },
];

const options = [
  ["power_only", "Only while plugged in"],
  ["changes_only", "Skip unchanged scheduled backups"],
  ["notify_success", "Notify on successful backup"],
  ["notify_failure", "Notify on backup failure"],
] as const;

interface Props {
  status: PluginStatus;
  onSaved: (next: PluginStatus) => void;
  closeModal?: () => void;
}

export const AutomaticBackupModal: React.FC<Props> = ({ status, onSaved, closeModal }) => {
  const [settings, setSettings] = useState(status.automatic);
  const scheduled = settings.trigger !== "qam";
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      onSaved(await updateDeviceConfig({ automatic: settings }));
      closeModal?.();
    } catch (err) {
      setError(errorText(err, "Could not save. Try again."));
      setSaving(false);
    }
  };

  return (
    <Modal title="Automatic backups" closeModal={closeModal} help={<>
          Uploads this device’s plugins and settings to {status.repo_owner}/{status.repo_name}.
          Settings can contain secrets. New plugins are included unless excluded.
          {status.include_heroic && " Includes Heroic matches and collections."}
          {settings.enabled && scheduled && !status.config_reset && " Overdue checks run after saving."}
        </>}>
        <DialogCheckbox
          controlled
          checked={settings.enabled}
          label="Enable on this device"
          onChange={(enabled) => setSettings((old) => ({ ...old, enabled }))}
        />
        {settings.enabled && (
          <>
            <div className={"dks-field" + (scheduled ? " dks-pair" : "")}>
              <div>
                <label>When to check</label>
                <Dropdown
                  rgOptions={[...triggers]}
                  selectedOption={settings.trigger}
                  onChange={(opt) => {
                    const trigger = triggers.find((item) => item.data === opt.data)?.data;
                    if (trigger) setSettings((old) => ({ ...old, trigger }));
                  }}
                />
              </div>
              {scheduled && <div>
                <label>Frequency</label>
                <Dropdown
                  rgOptions={intervals}
                  selectedOption={settings.interval_hours}
                  onChange={(opt) => setSettings((old) => ({ ...old, interval_hours: Number(opt.data) }))}
                />
              </div>}
            </div>
            {settings.trigger !== "schedule" && <p>Closing Quick Access from any tab backs up changes only.</p>}
            {options.filter(([key]) => scheduled || key !== "changes_only").map(([key, label]) => (
              <DialogCheckbox
                key={key}
                controlled
                checked={settings[key]}
                label={label}
                onChange={(value) => setSettings((old) => ({ ...old, [key]: value }))}
              />
            ))}
          </>
        )}
        {error && <p className="is-error" role="alert">{error}</p>}
        <Focusable flow-children="row" className="dks-actions">
          <DialogButton className="is-primary" onClick={save} disabled={saving}>
            {saving ? "Saving…" : "Save"}
          </DialogButton>
          <DialogButton onClick={closeModal}>Cancel</DialogButton>
        </Focusable>
    </Modal>
  );
};
