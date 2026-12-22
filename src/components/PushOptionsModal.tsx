import React, { useState } from "react";
import { DialogButton, DialogCheckbox, Focusable, ModalRoot } from "@decky/ui";
import { canExportHeroic, updateDeviceConfig } from "../api";
import type { PluginStatus, ScannedPlugin } from "../types";
import { SECRETS_WARNING } from "../utils/syncHelpers";

interface PushOptionsModalProps {
  closeModal?: () => void;
  plugins: ScannedPlugin[];
  initialExcluded: string[];
  initialHeroic: boolean;
  onSaved: (status: PluginStatus, notice?: string) => void;
  onBackUp: (excludedFolders: string[], includeHeroic: boolean) => void;
}

export const PushOptionsModal: React.FC<PushOptionsModalProps> = ({
  closeModal,
  plugins,
  initialExcluded,
  initialHeroic,
  onSaved,
  onBackUp,
}) => {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [includeHeroic, setIncludeHeroic] = useState(initialHeroic);
  const [excluded, setExcluded] = useState<Set<string>>(() => new Set(initialExcluded));

  const togglePlugin = (folderName: string, included: boolean) => {
    setExcluded((prev) => {
      const next = new Set(prev);
      if (included) {
        next.delete(folderName);
      } else {
        next.add(folderName);
      }
      return next;
    });
  };

  const includedCount = plugins.filter((p) => !excluded.has(p.folder_name)).length;

  const save = async (backUp: boolean) => {
    const folders = Array.from(excluded);
    const heroic = includeHeroic && plugins.some(p => p.heroic && !excluded.has(p.folder_name));
    setSaving(true);
    setError("");
    try {
      // Save first, so a cancelled or failed backup never loses the selection.
      const status = await updateDeviceConfig({ excluded_plugins: folders, include_heroic: heroic });
      onSaved(status, backUp ? "" : "Selection saved. It applies from the next backup.");
      closeModal?.();
      if (backUp) onBackUp(folders, heroic);
    } catch {
      setError("Could not save the selection. Try again.");
      setSaving(false);
    }
  };

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "460px", maxWidth: "600px" }}>
        <div style={{ fontSize: "19px", fontWeight: 700, marginBottom: "6px" }}>
          Plugins to Back Up
        </div>
        <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "12px" }}>
          Unchecked plugins are left out of future backups from this device. {SECRETS_WARNING}
        </div>

        <div
          style={{
            maxHeight: "min(340px, 40vh)",
            overflowY: "auto",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "6px",
            padding: "8px",
            marginBottom: "14px",
          }}
        >
          {plugins.map((plugin) => {
            const isIncluded = !excluded.has(plugin.folder_name);
            const tag =
              plugin.source_type === "store" ? "Store" : "Sideloaded ZIP";
            const extra = [
              `v${plugin.version}`,
              tag,
              plugin.heroic ? "Device settings stay local" : plugin.has_settings ? "Settings" : "No settings",
              plugin.requires_root ? "Root" : "",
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
                  checked={isIncluded}
                  label={plugin.display_name}
                  description={extra}
                  onChange={(checked) => togglePlugin(plugin.folder_name, checked)}
                />
                {plugin.heroic && isIncluded && (
                  <DialogCheckbox
                    controlled
                    checked={includeHeroic}
                    disabled={!includeHeroic && !canExportHeroic()}
                    label="Include Heroic matches and collections"
                    description={canExportHeroic()
                      ? "Includes sync preferences, Favorites and Hidden games in the private vault."
                      : "Load an updated Heroic Integration to include library data."}
                    onChange={setIncludeHeroic}
                  />
                )}
              </div>
            );
          })}
        </div>

        <div role="status" style={{ fontSize: "13px", marginBottom: "8px", color: error ? "#ffadad" : includedCount ? "#b8c6d1" : "#ffcf7c" }}>
          {error || (includedCount ? `${includedCount} of ${plugins.length} plugins selected` : "Select at least one plugin.")}
        </div>
        <Focusable flow-children="row" style={{ display: "flex", gap: "10px" }}>
          <DialogButton onClick={() => save(true)} disabled={saving || !includedCount} style={{ flex: 2 }}>
            Save &amp; Back Up
          </DialogButton>
          <DialogButton onClick={() => save(false)} disabled={saving || !includedCount} style={{ flex: 1 }}>
            Save
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>
            Cancel
          </DialogButton>
        </Focusable>
      </div>
    </ModalRoot>
  );
};
