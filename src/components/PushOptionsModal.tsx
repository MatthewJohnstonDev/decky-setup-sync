import React, { useState } from "react";
import { DialogButton, DialogCheckbox, Focusable, ModalRoot } from "@decky/ui";
import { canExportHeroic } from "../api";
import type { ScannedPlugin } from "../types";
import { SECRETS_WARNING } from "../utils/syncHelpers";

interface PushOptionsModalProps {
  closeModal?: () => void;
  plugins: ScannedPlugin[];
  initialExcluded: string[];
  initialHeroic: boolean;
  onPushSelected: (excludedFolders: string[], includeHeroic: boolean) => void;
}

export const PushOptionsModal: React.FC<PushOptionsModalProps> = ({
  closeModal,
  plugins,
  initialExcluded,
  initialHeroic,
  onPushSelected,
}) => {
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

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "460px", maxWidth: "600px" }}>
        <div style={{ fontSize: "19px", fontWeight: 700, marginBottom: "6px" }}>
          Choose Plugins to Include in Backup
        </div>
        <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "12px" }}>
          Unchecked plugins are excluded from this device&apos;s backup folder in GitHub. {SECRETS_WARNING}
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

        <Focusable flow-children="row" style={{ display: "flex", gap: "10px" }}>
          <DialogButton
            onClick={() => {
              closeModal?.();
              onPushSelected(Array.from(excluded), includeHeroic && plugins.some(p => p.heroic && !excluded.has(p.folder_name)));
            }}
            style={{ flex: 2 }}
          >
            Backup Selected ({includedCount}/{plugins.length})
          </DialogButton>
          <DialogButton onClick={closeModal} style={{ flex: 1 }}>
            Cancel
          </DialogButton>
        </Focusable>
      </div>
    </ModalRoot>
  );
};
