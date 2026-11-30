import React, { useState } from "react";
import {
  DialogButton,
  DialogCheckbox,
  Focusable,
  ModalRoot,
  ToggleField,
} from "@decky/ui";
import { FaExclamationTriangle } from "react-icons/fa";
import type { MasterStatus, ScannedPlugin } from "../types";
import { formatRelativeTime } from "../utils/syncHelpers";

interface PublishMasterModalProps {
  closeModal?: () => void;
  plugins: ScannedPlugin[];
  deviceSpecificPlugins: string[];
  excludedPlugins: string[];
  masterStatus: MasterStatus | null;
  onPullMasterFirst: () => void;
  onPublish: (opts: {
    selectedFolders: string[];
    mode: "merge" | "replace";
    allowBehind: boolean;
    alsoBackupDevice: boolean;
  }) => void;
}

export const PublishMasterModal: React.FC<PublishMasterModalProps> = ({
  closeModal,
  plugins,
  deviceSpecificPlugins,
  excludedPlugins,
  masterStatus,
  onPullMasterFirst,
  onPublish,
}) => {
  const pinnedSet = new Set(deviceSpecificPlugins);
  const excludedSet = new Set(excludedPlugins);
  const isBehind = Boolean(masterStatus?.is_behind);

  const [selected, setSelected] = useState<Set<string>>(() => {
    const initial = new Set<string>();
    for (const p of plugins) {
      if (!pinnedSet.has(p.folder_name) && !excludedSet.has(p.folder_name)) {
        initial.add(p.folder_name);
      }
    }
    return initial;
  });

  const [alsoBackupDevice, setAlsoBackupDevice] = useState<boolean>(true);
  const [replaceMaster, setReplaceMaster] = useState<boolean>(false);

  const togglePlugin = (folder: string, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) {
        next.add(folder);
      } else {
        next.delete(folder);
      }
      return next;
    });
  };

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "480px", maxWidth: "620px" }}>
        <div style={{ fontSize: "19px", fontWeight: 700, marginBottom: "6px" }}>
          Publish to Shared Master
        </div>
        <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "10px" }}>
          Selected plugins update <code>master/plugins/</code> for all of your devices.
          Pinned device-specific plugins start unchecked.
        </div>

        {isBehind && (
          <div
            style={{
              background: "rgba(245, 158, 11, 0.16)",
              border: "1px solid rgba(245, 158, 11, 0.45)",
              color: "#fde68a",
              padding: "10px 12px",
              borderRadius: "8px",
              fontSize: "12px",
              marginBottom: "10px",
              lineHeight: 1.45,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "6px", fontWeight: 700, marginBottom: "4px" }}>
              <FaExclamationTriangle size={12} /> Master is ahead of this device
            </div>
            <div>
              Master was updated to <strong>Rev {masterStatus?.revision}</strong> by{" "}
              <strong>{masterStatus?.last_published_by_name}</strong> (
              {formatRelativeTime(masterStatus?.updated_at || "")}). Pulling first ensures you
              don&apos;t miss changes made there, or keep Merge enabled to update only selected
              plugins below.
            </div>
            <div style={{ marginTop: "8px" }}>
              <DialogButton
                onClick={() => {
                  closeModal?.();
                  onPullMasterFirst();
                }}
                style={{ width: "auto", padding: "6px 12px" }}
              >
                Pull From Master First (Recommended)
              </DialogButton>
            </div>
          </div>
        )}

        <div
          style={{
            maxHeight: "260px",
            overflowY: "auto",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "6px",
            padding: "8px",
            marginBottom: "10px",
          }}
        >
          {plugins.map((plugin) => {
            const isSelected = selected.has(plugin.folder_name);
            const isPinned = pinnedSet.has(plugin.folder_name);
            const desc = [
              `v${plugin.version}`,
              plugin.source_type === "store" ? "Store" : "Sideloaded",
              isPinned ? "Pinned Device-Specific" : "",
              plugin.has_settings ? "Settings" : "No settings",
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
                  checked={isSelected}
                  label={plugin.display_name}
                  description={desc}
                  onChange={(checked) => togglePlugin(plugin.folder_name, checked)}
                />
              </div>
            );
          })}
        </div>

        <div style={{ marginBottom: "10px" }}>
          <ToggleField
            label="Also update this device's private backup"
            description="Saves all local plugins (including device-specific pins) into devices/<this-device>/."
            checked={alsoBackupDevice}
            onChange={setAlsoBackupDevice}
          />
          {!isBehind && (
            <ToggleField
              label="Replace entire Master plugin list"
              description="Off = safely merge selected plugins into Master without removing other devices' plugins."
              checked={replaceMaster}
              onChange={setReplaceMaster}
            />
          )}
        </div>

        <Focusable flow-children="row" style={{ display: "flex", gap: "10px" }}>
          <DialogButton
            disabled={selected.size === 0}
            onClick={() => {
              closeModal?.();
              onPublish({
                selectedFolders: Array.from(selected),
                mode: !isBehind && replaceMaster ? "replace" : "merge",
                allowBehind: isBehind,
                alsoBackupDevice,
              });
            }}
            style={{ flex: 2 }}
          >
            {isBehind
              ? `Merge Selected (${selected.size}) Into Master`
              : `Publish (${selected.size}) to Master`}
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>
            Cancel
          </DialogButton>
        </Focusable>
      </div>
    </ModalRoot>
  );
};
