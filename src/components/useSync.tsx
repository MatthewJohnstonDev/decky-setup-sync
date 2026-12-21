import React, { useEffect, useState } from "react";
import { ConfirmModal, showModal } from "@decky/ui";
import { getStatus, pushSnapshot, undoLastPull } from "../api";
import type { PluginStatus } from "../types";
import { undoLabel, undoSource } from "../utils/syncHelpers";

// Quick Access and the full-screen route may both be mounted, even in different Steam windows.
export function createSyncSession(onStatus: (status: PluginStatus) => void) {
  let state = { status: null as PluginStatus | null, busy: "", error: "", warning: "", notice: "" };
  const listeners = new Set<(snapshot: typeof state) => void>();
  let timer: number | undefined;
  let generation = 0;
  function update(change: Partial<typeof state>) {
    state = { ...state, ...change };
    if (change.status) {
      generation++;
      onStatus(change.status);
    }
    listeners.forEach(listener => listener(state));
  }
  async function refresh() {
    const id = ++generation;
    if (!state.status && state.error) update({ error: "" });
    try {
      const status = await getStatus();
      if (id === generation) update({ status, ...(!state.status && { error: "" }) });
    } catch {
      if (!state.status) update({ error: "Could not reach Decky Sync." });
    }
  }
  function subscribe(listener: (snapshot: typeof state) => void) {
    // Reopening the panel should not repeat the result of an old backup.
    if (!listeners.size && !state.busy) state = { ...state, notice: "", warning: "", error: "" };
    listeners.add(listener);
    listener(state);
    void refresh();
    timer ??= window.setInterval(() => { if (state.status?.automatic.enabled) void refresh(); }, 10000);
    return () => {
      listeners.delete(listener);
      if (!listeners.size) {
        window.clearInterval(timer);
        timer = undefined;
      }
    };
  }
  async function run(busy: string, operation: () => Promise<void>) {
    if (state.busy) return;
    update({ busy, notice: "", warning: "", error: "" });
    try {
      await operation();
    } catch (err) {
      update({ error: err instanceof Error ? err.message : String(err) });
    } finally {
      update({ busy: "" });
    }
  }
  function backup(excluded?: string[], heroic = state.status?.include_heroic) {
    const status = state.status;
    if (!status || !status.repo_configured) return;
    const perform = () => run("Backing up…", async () => {
      const result = await pushSnapshot(excluded, heroic);
      if (!result.ok) throw Error(result.error || "Backup failed.");
      const warnings = result.warnings?.map(w => w.message).join(" ");
      update({ status: result.plugin_status ?? status, notice: `Backed up ${result.included_count} plugins.`,
        warning: warnings || "", error: "" });
    });
    if (!status.backup_review) return perform();
    showModal(<ConfirmModal strTitle="Review before backing up"
      strDescription={[status.backup_message, status.missing_plugins.length > 0 && `Missing: ${status.missing_plugins.join(", ")}.`,
        "This replaces the latest backup in this device’s vault folder. You can still restore earlier versions from History."].filter(Boolean).join(" ")}
      strOKButtonText="Back Up Anyway" strCancelButtonText="Cancel" onOK={perform} />);
  }
  function undo() {
    const status = state.status;
    if (!status?.rollback_available) return;
    showModal(<ConfirmModal strTitle={undoLabel(status) + "?"}
      strDescription={undoSource(status) + ". Restore previous local files and restart Decky Loader. Heroic matches and Steam changes already applied will stay in place."}
      strOKButtonText="Undo & Restart" strCancelButtonText="Cancel"
      onOK={() => run("Restoring previous files…", async () => {
        const result = await undoLastPull(true);
        if (!result.ok) throw Error(result.error || "Undo failed.");
        update({ notice: result.restart_scheduled ? "Restarting Decky Loader…" : "Undo complete. Restart Decky Loader manually." });
        await refresh();
      })} />);
  }
  return { snapshot: () => state, subscribe, refresh, run, backup, undo,
    save: (status: PluginStatus) => update({ status, notice: "", warning: "", error: "" }) };
}

export interface SyncProps { session: ReturnType<typeof createSyncSession> }

export function useSync(session: SyncProps["session"]) {
  const [state, setState] = useState(session.snapshot);
  useEffect(() => session.subscribe(setState), [session]);
  return state;
}
