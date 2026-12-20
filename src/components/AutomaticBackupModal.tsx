import React, { useState } from "react";
import { DialogButton, DialogCheckbox, Dropdown, Focusable, ModalRoot } from "@decky/ui";
import { updateDeviceConfig } from "../api";
import type { PluginStatus } from "../types";

const triggers = [
  { data: "schedule", label: "Schedule only" },
  { data: "qam", label: "Quick Access close only" },
  { data: "both", label: "Both schedule and menu close" },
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
  const [error, setError] = useState(false);

  const save = async () => {
    setSaving(true);
    try {
      onSaved(await updateDeviceConfig({ automatic: settings }));
      closeModal?.();
    } catch {
      setError(true);
      setSaving(false);
    }
  };

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ maxWidth: "490px", padding: "6px" }}>
        <div style={{ fontSize: "19px", fontWeight: 700 }}>Automatic Backups</div>
        <p style={{ fontSize: "13px", lineHeight: 1.4, color: "#b8c6d1", overflowWrap: "anywhere" }}>
          Uploads this device’s plugins and settings to {status.repo_owner}/{status.repo_name}.
          Settings can contain secrets. New plugins are included unless excluded.
          {status.include_heroic && " Includes Heroic matches and collections."}
          {scheduled && " Overdue checks run after saving."}
        </p>
        <DialogCheckbox
          controlled
          checked={settings.enabled}
          label="Enable on this device"
          onChange={(enabled) => setSettings((old) => ({ ...old, enabled }))}
        />
        {settings.enabled && (
          <>
            <div style={{ display: "grid", gap: "6px", margin: "8px 0" }}>
              <Dropdown
                rgOptions={[...triggers]}
                selectedOption={settings.trigger}
                onChange={(opt) => {
                  const trigger = triggers.find((item) => item.data === opt.data)?.data;
                  if (trigger) setSettings((old) => ({ ...old, trigger }));
                }}
              />
              {settings.trigger !== "schedule" && (
                <div style={{ fontSize: "13px" }}>
                  Closing Quick Access from any tab backs up changes only.
                </div>
              )}
              {scheduled && (
                <Dropdown
                  rgOptions={intervals}
                  selectedOption={settings.interval_hours}
                  onChange={(opt) => setSettings((old) => ({ ...old, interval_hours: Number(opt.data) }))}
                />
              )}
            </div>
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
        {error && <div style={{ color: "#fca5a5" }}>Could not save backup preferences.</div>}
        <Focusable flow-children="row" style={{ display: "flex", gap: "10px", marginTop: "12px" }}>
          <DialogButton onClick={save} disabled={saving} style={{ flex: 1 }}>
            {saving ? "Saving…" : "Save"}
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>Cancel</DialogButton>
        </Focusable>
      </div>
    </ModalRoot>
  );
};
