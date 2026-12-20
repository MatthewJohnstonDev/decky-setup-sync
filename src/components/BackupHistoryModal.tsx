import React, { useEffect, useState } from "react";
import { DialogButton, Focusable, ModalRoot } from "@decky/ui";
import { listBackupHistory } from "../api";
import type { BackupHistoryPage, BackupVersion } from "../types";
import { backupVersionLabel } from "../utils/syncHelpers";
import { InlineSpinner } from "./InlineSpinner";

interface Props {
  deviceName: string;
  onSelect: (backup: BackupVersion) => void;
  closeModal?: () => void;
}

export const BackupHistoryModal: React.FC<Props> = ({ deviceName, onSelect, closeModal }) => {
  const [pages, setPages] = useState<BackupHistoryPage[]>([]);
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");
  const page = pages[index];
  const cursor = pages[index - 1]?.next_cursor ?? null;

  useEffect(() => {
    if (page || error) return;
    let active = true;
    listBackupHistory(cursor).then((result) => {
      if (!active) return;
      if (result.ok) setPages((previous) => [...previous, result]);
      else setError(result.error || "Could not load backup history.");
    }).catch(() => {
      if (active) setError("Could not reach Decky Sync.");
    });
    return () => { active = false; };
  }, [cursor, page, error]);

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <Focusable flow-children="column" style={{ width: "460px", display: "grid", gap: "8px" }}>
        <div style={{ fontSize: "19px", fontWeight: 700 }}>Backup History</div>
        <div style={{ fontSize: "13px", lineHeight: 1.4, color: "#b8c6d1", overflowWrap: "anywhere" }}>
          Choose a backup of <strong>{deviceName}</strong> to review. You’ll select which plugins
          and settings to restore before anything changes.
        </div>
        {error ? (
          <>
            <div style={{ fontSize: "13px", color: "#fca5a5", overflowWrap: "anywhere" }}>{error}</div>
            <DialogButton onClick={() => setError("")}>Retry</DialogButton>
          </>
        ) : !page ? (
          <div><InlineSpinner /> Loading backups…</div>
        ) : page.versions.length === 0 ? (
          <div>No backups found for this device. Use Back Up Now to create one.</div>
        ) : page.versions.map((backup, row) => (
          <DialogButton key={backup.revision} onClick={() => {
            closeModal?.();
            onSelect(backup);
          }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span>{backupVersionLabel(backup)}</span>
              {index === 0 && row === 0 && <span style={{ fontSize: "13px" }}>Latest</span>}
            </div>
          </DialogButton>
        ))}
        <Focusable flow-children="row" style={{ display: "flex", gap: "8px" }}>
          {index > 0 && (
            <DialogButton style={{ flex: 1 }} disabled={!page && !error} onClick={() => {
              setError("");
              setIndex(index - 1);
            }}>← Newer</DialogButton>
          )}
          {page?.next_cursor && (
            <DialogButton style={{ flex: 1 }} onClick={() => setIndex(index + 1)}>Older →</DialogButton>
          )}
          <DialogButton style={{ flex: 1 }} onClick={closeModal}>Close</DialogButton>
        </Focusable>
      </Focusable>
    </ModalRoot>
  );
};
