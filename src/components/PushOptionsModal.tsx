import React, { useState } from "react";
import { DialogButton, DialogCheckbox, Focusable } from "@decky/ui";
import { canExportHeroic, updateDeviceConfig } from "../api";
import type { PluginStatus, ScannedPlugin } from "../types";
import { plural, SECRETS_WARNING } from "../utils/syncHelpers";
import { Modal } from "./Modal";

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
    <Modal title="Plugins to back up" closeModal={closeModal}
      help={"Unchecked plugins are left out of future backups from this device. " + SECRETS_WARNING}>
        <div className="dks-picker">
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
              <div key={plugin.folder_name}>
                <DialogCheckbox
                  controlled
                  checked={isIncluded}
                  label={plugin.display_name}
                  description={extra}
                  onChange={(checked) => togglePlugin(plugin.folder_name, checked)}
                />
                {plugin.heroic && isIncluded && <div className="dks-nested">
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
                </div>}
              </div>
            );
          })}
        </div>

        <p role="status" className={error ? "is-error" : includedCount ? "" : "is-warn"}>
          {error || (includedCount ? `${includedCount} of ${plural(plugins.length)} selected` : "Select at least one plugin.")}
        </p>
        <Focusable flow-children="row" className="dks-actions">
          <DialogButton className="is-primary is-wide" onClick={() => save(true)} disabled={saving || !includedCount}>
            Save &amp; Back Up
          </DialogButton>
          <DialogButton onClick={() => save(false)} disabled={saving || !includedCount}>
            Save
          </DialogButton>
          <DialogButton onClick={closeModal}>
            Cancel
          </DialogButton>
        </Focusable>
    </Modal>
  );
};
