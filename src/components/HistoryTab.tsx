import React, { useEffect, useState } from "react";
import { DialogButton, Focusable } from "@decky/ui";
import { FiArchive, FiRotateCcw } from "react-icons/fi";
import { listBackupHistory, openWizard } from "../api";
import type { BackupHistoryPage, PluginStatus } from "../types";
import { backupDateLabel, undoLabel, undoSource } from "../utils/syncHelpers";
import { Entry } from "./Entry";
import { InlineSpinner } from "./InlineSpinner";

interface Props {
  status: PluginStatus;
  busy: boolean;
  onUndo: () => void;
}

/** Mount with a key that changes with the device folder and latest backup, so old pages are dropped. */
export const HistoryTab: React.FC<Props> = ({ status, busy, onUndo }) => {
  const [pages, setPages] = useState<BackupHistoryPage[]>([]);
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");
  const linked = status.authenticated && status.repo_configured;
  const page = pages[index];
  const cursor = pages[index - 1]?.next_cursor ?? null;

  useEffect(() => {
    if (!linked || page || error) return;
    let active = true;
    listBackupHistory(cursor).then((result) => {
      if (!active) return;
      if (result.ok) setPages((previous) => [...previous, result]);
      else setError(result.error || "Could not load backup history.");
    }).catch(() => {
      if (active) setError("Could not reach Decky Sync.");
    });
    return () => { active = false; };
  }, [linked, cursor, page, error]);

  return <>
    <h2>Backup history</h2>
    <small style={{ marginBottom: "12px" }}>{status.display_name} · Choose a backup to review before restoring.</small>
    {!linked ? <div className="dks-empty">Connect a private vault to see this device’s backups.</div>
      : error ? <div className="dks-notice">
        <span>{error}</span>
        <DialogButton className="dks-button" onClick={() => { setPages([]); setIndex(0); setError(""); }}>Retry</DialogButton>
      </div>
      : !page ? <div className="dks-line"><InlineSpinner /> Loading backups…</div>
      : !page.versions.length ? <div className="dks-empty">No backups yet. Back up this device to save your first version.</div>
      : <div className="dks-list">
        {page.versions.map((backup, row) => (
          <Entry key={backup.revision} icon={<FiArchive size={20} />} title={backupDateLabel(backup.date)}
            detail={"Version " + backup.revision.slice(0, 8)} end={!index && !row ? "Latest · Review" : "Review"}
            action="Review" onClick={() => openWizard(status.device_id, backup)} />
        ))}
      </div>}
    {(index > 0 || page?.next_cursor) && (
      <Focusable flow-children="row" className="dks-actions" style={{ marginTop: "10px" }}>
        {index > 0 && <DialogButton className="dks-button" disabled={!page && !error} onClick={() => {
          setError("");
          setIndex(index - 1);
        }}>← Newer</DialogButton>}
        {page?.next_cursor && <DialogButton className="dks-button" onClick={() => setIndex(index + 1)}>Older →</DialogButton>}
      </Focusable>
    )}
    {status.rollback_available && <div className="dks-undo">
      <Entry icon={<FiRotateCcw size={20} />} title={undoLabel(status)} disabled={busy}
        detail={undoSource(status) + " · Restores the previous local files, even offline"} end="Undo" action="Undo" onClick={onUndo} />
    </div>}
  </>;
};
