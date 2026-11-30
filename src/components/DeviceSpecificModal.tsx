import React, { useState } from "react";
import { DialogButton, DialogCheckbox, Focusable, ModalRoot } from "@decky/ui";
import { setDeviceSpecificPlugins } from "../api";
import type { PluginStatus, ScannedPlugin } from "../types";

interface DeviceSpecificModalProps {
  closeModal?: () => void;
  plugins: ScannedPlugin[];
  initialPinned: string[];
  onSaved: (nextStatus: PluginStatus) => void;
}

export const DeviceSpecificModal: React.FC<DeviceSpecificModalProps> = ({
  closeModal,
  plugins,
  initialPinned,
  onSaved,
}) => {
  const [pinned, setPinned] = useState<Set<string>>(() => new Set(initialPinned));
  const [saving, setSaving] = useState(false);

  const toggle = (folder: string, checked: boolean) => {
    setPinned((prev) => {
      const next = new Set(prev);
      if (checked) {
        next.add(folder);
      } else {
        next.delete(folder);
      }
      return next;
    });
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await setDeviceSpecificPlugins(Array.from(pinned));
      if (res.ok && res.plugin_status) {
        onSaved(res.plugin_status);
      }
      closeModal?.();
    } finally {
      setSaving(false);
    }
  };

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "460px", maxWidth: "600px" }}>
        <div style={{ fontSize: "19px", fontWeight: 700, marginBottom: "6px" }}>
          Device-Specific Plugins (Pinned Local)
        </div>
        <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "12px" }}>
          Checked plugins stay backed up in this device&apos;s own folder, but are skipped
          when publishing to or pulling from <strong>Shared Master</strong> (ideal for
          PowerTools, TDP, or screen-specific tweaks).
        </div>

        <div
          style={{
            maxHeight: "340px",
            overflowY: "auto",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "6px",
            padding: "8px",
            marginBottom: "14px",
          }}
        >
          {plugins.map((plugin) => {
            const isPinned = pinned.has(plugin.folder_name);
            const desc = [
              `v${plugin.version}`,
              plugin.hardware_sensitive ? "Hardware-sensitive" : "",
              plugin.has_settings ? "Has settings" : "No settings",
            ]
              .filter(Boolean)
              .join(" · ");

            return (
              <div
                key={plugin.folder_name}
                style={{
                  borderBottom: "1px solid rgba(255,255,255,0.06)",
                  paddingBottom: "4px",
                  marginBottom: "4px",
                }}
              >
                <DialogCheckbox
                  controlled
                  checked={isPinned}
                  label={plugin.display_name}
                  description={desc}
                  onChange={(checked) => toggle(plugin.folder_name, checked)}
                />
              </div>
            );
          })}
        </div>

        <Focusable flow-children="row" style={{ display: "flex", gap: "10px" }}>
          <DialogButton onClick={handleSave} disabled={saving} style={{ flex: 2 }}>
            {saving ? "Saving..." : `Save Pins (${pinned.size} device-specific)`}
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>
            Cancel
          </DialogButton>
        </Focusable>
      </div>
    </ModalRoot>
  );
};
