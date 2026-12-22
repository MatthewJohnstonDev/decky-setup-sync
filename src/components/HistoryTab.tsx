import React, { useEffect, useReducer, useRef, useState } from "react";
import { DialogButton, Focusable } from "@decky/ui";
import { FiArchive, FiRotateCcw } from "react-icons/fi";
import { historyState, listBackupHistory, openWizard } from "../api";
import type { PluginStatus } from "../types";
import { backupDateLabel, errorText, undoLabel, undoSource } from "../utils/syncHelpers";
import { Entry } from "./Entry";
import { InlineSpinner } from "./InlineSpinner";
import { TabHeading } from "./TabHeading";
import { useListFocus } from "./useListFocus";

interface Props {
  /** Vault and device folder, or an empty string when no vault is linked. */
  vault: string;
  status: PluginStatus;
  working: string;
  /** Increases each time the user asks for a refresh. */
  reloads: number;
  onUndo: () => void;
}

/** Mount with a key that changes with the vault, so pages from another one are dropped. */
export const HistoryTab: React.FC<Props> = ({ vault, status, working, reloads, onUndo }) => {
  if (historyState.vault !== vault) {
    Object.assign(historyState, { vault, lastPushed: "", pages: [], index: 0, focus: { row: "", control: 0 } });
  }
  const { pages, index } = historyState;
  const [, redraw] = useReducer((count: number) => count + 1, 0);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState<{ message: string; cursor: string | null } | null>(null);
  const mounted = useRef(true);
  const request = useRef(0);
  const seenReloads = useRef(reloads);
  const list = useListFocus(historyState.focus);
  const page = pages[index];
  const outdated = pages.length > 0 && historyState.lastPushed !== status.last_pushed_at;

  // The current page stays on screen until its replacement arrives.
  const load = async (cursor: string | null) => {
    const lastPushed = status.last_pushed_at;
    const id = ++request.current;
    setLoading(true);
    setFailed(null);
    try {
      const result = await listBackupHistory(cursor);
      if (id !== request.current || historyState.vault !== vault) return;
      if (!result.ok) throw Error(result.error || "Could not load backup history.");
      // Keep the page even if this tab closed meanwhile. The backend has already moved past it.
      if (!cursor) Object.assign(historyState, { lastPushed, pages: [result], index: 0 });
      else if (historyState.pages[historyState.pages.length - 1]?.next_cursor === cursor) {
        historyState.pages = [...historyState.pages, result];
        historyState.index = historyState.pages.length - 1;
      }
    } catch (err) {
      if (mounted.current && id === request.current) setFailed({ message: errorText(err), cursor });
    } finally {
      if (mounted.current && id === request.current) {
        setLoading(false);
        redraw();
      }
    }
  };
  const show = (next: number) => {
    setFailed(null);
    historyState.index = next;
    redraw();
  };

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const retry = () => {
    if (failed?.cursor && failed.cursor !== pages[pages.length - 1]?.next_cursor) show(pages.length - 1);
    else void load(failed?.cursor ?? null);
  };
  useEffect(() => {
    const asked = seenReloads.current !== reloads;
    seenReloads.current = reloads;
    // Never pull someone away from an older page they are reading, unless they ask.
    if (vault && (asked || !historyState.pages.length || (outdated && !historyState.index))) void load(null);
  }, [vault, status.last_pushed_at, reloads]);

  return <>
    <TabHeading title="Backup history" working={working || (loading && page ? "Loading backups…" : "")}
      detail={`${status.display_name} · Choose a backup to review before restoring.`} />
    {status.rollback_available && <div className="dks-undo">
      <Entry icon={<FiRotateCcw size={20} />} title={undoLabel(status)} disabled={!!working}
        detail={undoSource(status) + " · Restores the previous local files, even offline"} end="Undo" action="Undo" onClick={onUndo} />
    </div>}
    {failed && <div className="dks-notice">
      <span>{failed.message}</span>
      <DialogButton className="dks-button" onClick={retry}>Retry</DialogButton>
    </div>}
    {outdated && index > 0 && !loading && <div className="dks-notice">
      <span>Newer backups are available.</span>
      <DialogButton className="dks-button" onClick={() => load(null)}>Show Newest</DialogButton>
    </div>}
    {!vault ? <div className="dks-empty">Connect a private vault to see this device’s backups.</div>
      : !page ? !failed && <div className="dks-line"><InlineSpinner /> Loading backups…</div>
      : !page.versions.length ? <div className="dks-empty">No backups yet. Back up this device to save your first version.</div>
      : <div className="dks-list" {...list}>
        {page.versions.map((backup, row) => <div key={backup.revision} data-row={backup.revision}>
          <Entry icon={<FiArchive size={20} />} title={backupDateLabel(backup.date)}
            detail={"Version " + backup.revision.slice(0, 8)} end={!index && !row ? "Latest · Review" : "Review"}
            action="Review" onClick={() => openWizard(status.device_id, backup)} />
        </div>)}
      </div>}
    {(index > 0 || page?.next_cursor) && (
      <Focusable flow-children="row" className="dks-actions" style={{ marginTop: "10px" }}>
        {index > 0 && <DialogButton className="dks-button" onClick={() => show(index - 1)}>← Newer</DialogButton>}
        {page?.next_cursor && <DialogButton className="dks-button" onClick={() => {
          if (pages[index + 1]) show(index + 1);
          else if (!loading) void load(page.next_cursor ?? null);
        }}>Older →</DialogButton>}
      </Focusable>
    )}
  </>;
};
