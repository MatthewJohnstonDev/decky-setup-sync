import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  DialogButton,
  DialogCheckbox,
  Focusable,
  Navigation,
  NavEntryPositionPreferences,
  ProgressBarWithInfo,
} from "@decky/ui";
import { FiAlertTriangle, FiArrowRight, FiCheckCircle, FiCheckSquare, FiShield, FiSquare } from "react-icons/fi";
import { computeDiff, dismissFailure, getPullProgress, pullWizardState, startPull } from "../api";
import type { DeviceDiffResponse, DiffItem, HeroicChoice, PullProgress, PullSelection } from "../types";
import {
  backupVersionLabel,
  buildDefaultSelections,
  DIFF_GROUP_ORDER,
  HEROIC_LABELS,
  describeDiffItem,
  describeFailure,
  describeSelection,
  formatSettingsDiffDetails,
  groupDiffItems,
  installAction,
  plural,
  summarizePullPlan,
} from "../utils/syncHelpers";
import type { ListFocus } from "../utils/listFocus";
import { InlineSpinner } from "./InlineSpinner";
import { Styles } from "./styles";
import { useListFocus } from "./useListFocus";

/** The step's list. Going back to it returns to the same control. */
const PluginList: React.FC<{ focus: ListFocus; children: React.ReactNode }> = ({ focus, children }) => (
  <Focusable className="dks-column dks-scroll" flow-children="column" {...useListFocus(focus)}
    navEntryPreferPosition={NavEntryPositionPreferences.MAINTAIN_X}>{children}</Focusable>
);

type WizardStep = "select" | "review" | "apply";

const NOTHING = { install_plugin: false, import_settings: false, uninstall_local: false };

export const PullWizardPage: React.FC = () => {
  const [{ selectedRemoteDeviceId: remoteDeviceId, backup }] = useState(() => ({ ...pullWizardState }));
  const operation = backup ? "Restore" : "Import";

  const [step, setStep] = useState<WizardStep>("select");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string>("");
  const [diff, setDiff] = useState<DeviceDiffResponse | null>(null);
  const [selections, setSelections] = useState<Record<string, PullSelection>>({});
  const [showIdentical, setShowIdentical] = useState<boolean>(false);
  const [progress, setProgress] = useState<PullProgress | null>(null);
  const [started, setStarted] = useState(false);
  const [lost, setLost] = useState(false);
  const [focus] = useState<ListFocus>({ row: "", control: 0 });

  const loadDiff = useCallback(async () => {
    if (!remoteDeviceId) {
      setError("No remote device selected. Open Decky Sync and choose a device first.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await computeDiff(remoteDeviceId, backup?.revision);
      if (!res.ok || !res.items) {
        setError(res.error || "Failed to load device comparison.");
        return;
      }
      setDiff(res);
      setSelections(buildDefaultSelections(res.items));
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, [remoteDeviceId, backup]);

  useEffect(() => {
    loadDiff();
  }, [loadDiff]);

  useEffect(() => {
    if (step !== "apply") return;
    pullWizardState.applying = true;
    return () => { pullWizardState.applying = false; };
  }, [step]);

  useEffect(() => {
    if (step !== "apply" || !started) {
      return;
    }
    let cancelled = false;
    let lastReply = Date.now();
    const interval = setInterval(async () => {
      if (cancelled) {
        return;
      }
      // A restarting Decky may reject calls or never answer them.
      if (Date.now() - lastReply > 10000) setLost(true);
      try {
        const p = await getPullProgress();
        if (!cancelled) {
          lastReply = Date.now();
          // A backend that restarted has forgotten this import.
          setLost(p.status === "idle");
          if (p.status !== "idle") setProgress(p);
          if (p.status === "completed" || p.status === "failed") {
            clearInterval(interval);
          }
        }
      } catch {
        // When plugin_loader.service restarts, backend drops momentarily; keep last known state.
      }
    }, 350);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [step, started]);

  const items = diff?.items || [];
  const grouped = useMemo(() => groupDiffItems(items), [items]);
  const planSummary = useMemo(
    () => summarizePullPlan(items, selections),
    [items, selections]
  );

  const updateSelection = (
    folderName: string,
    patch: Partial<PullSelection>
  ) => {
    setSelections((prev) => {
      const current = prev[folderName] ?? { ...NOTHING, folder_name: folderName };
      return {
        ...prev,
        [folderName]: { ...current, ...patch },
      };
    });
  };

  const applyRecommendedAll = () => {
    setSelections(buildDefaultSelections(items));
  };

  const clearAllSelections = () => {
    const empty: Record<string, PullSelection> = {};
    for (const item of items) {
      empty[item.folder_name] = { ...NOTHING, folder_name: item.folder_name };
    }
    setSelections(empty);
  };

  const handleConfirmApply = async () => {
    if (!remoteDeviceId) {
      return;
    }
    const chosen = Object.values(selections).filter(
      (s) => s.install_plugin || s.import_settings || s.uninstall_local || s.portable?.length
    );
    setProgress(null);
    setStarted(false);
    setLost(false);
    setError("");
    setStep("apply");
    try {
      const res = await startPull(remoteDeviceId, chosen, true, backup?.revision);
      if (!res.ok) {
        throw new Error(res.error || `Failed to start ${operation.toLowerCase()}.`);
      }
      setStarted(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStep("review");
    }
  };

  // The user has read the outcome here, so Home need not repeat it. Recovery steps stay there.
  const closeFailure = (next: () => void) => {
    if (failure && failure.outcome !== "recovery") dismissFailure(failure.outcome).catch(() => {});
    next();
  };

  const toggle = (label: string, checked: boolean, onChange: (checked: boolean) => void, danger = false) => (
    <DialogButton className={"dks-toggle" + (danger ? " is-danger" : "")} aria-pressed={checked} onClick={() => onChange(!checked)}
      onOKActionDescription={checked ? "Deselect" : "Select"}>
      {checked ? <FiCheckSquare size={18} /> : <FiSquare size={18} />} {label}
    </DialogButton>
  );

  const renderPluginRow = (item: DiffItem) => {
    const sel = selections[item.folder_name] ?? { ...NOTHING, folder_name: item.folder_name };
    const update = (patch: Partial<PullSelection>) => updateSelection(item.folder_name, patch);
    const local = item.status === "local_only";
    const leftover = item.status === "missing_locally" && item.has_local_settings && item.has_remote_settings;
    const showSettings = item.has_remote_settings && item.settings_diff.differs && item.status !== "settings_differ";
    const settingsNote = item.heroic ? formatSettingsDiffDetails(item)
      : leftover ? "Existing settings found · " + formatSettingsDiffDetails(item)
      : showSettings ? "Settings " + formatSettingsDiffDetails(item) : "";
    const downgrade = installAction(item) === "Downgrade";
    const choices = (Object.keys(HEROIC_LABELS) as HeroicChoice[]).filter(key => item.portable_counts?.[key]);

    return (
      <div key={item.folder_name} className="dks-plugin" data-row={item.folder_name}>
        <Focusable flow-children="row" navEntryPreferPosition={NavEntryPositionPreferences.MAINTAIN_X}
          className={"dks-row" + (local || item.heroic ? " is-single" : "")}>
          <div>
            <strong>{item.display_name}</strong>
            {item.source_type !== "store" && <span className="dks-tag">Sideloaded</span>}
            {item.requires_root && <span className="dks-tag">Root</span>}
            <small className={downgrade ? "is-warn" : ""}>
              {[describeDiffItem(item), !local && settingsNote].filter(Boolean).join(" · ")}
            </small>
            {item.hardware_warning && <small className="is-warn">
              <FiAlertTriangle size={12} /> Made for different hardware · Unchecked by default
            </small>}
            {!item.can_install && !local && <small className="is-warn">
              {item.source_type !== "store" ? "This backup has no plugin ZIP. Install the plugin manually."
                : backup ? "This version has no verified Store download. You can still restore available settings."
                : "Back up the source device again to refresh its Store download."}
            </small>}
          </div>
          {local
            ? toggle("Remove", sel.uninstall_local, (uninstall_local) => update({ uninstall_local }), true)
            : <>
              {item.can_install
                ? toggle(installAction(item), sel.install_plugin, (install_plugin) => update({ install_plugin }))
                : <span className="dks-none">Unavailable</span>}
              {!item.heroic && (item.has_remote_settings
                ? toggle("Settings", sel.import_settings, (import_settings) => update({ import_settings }))
                : <span className="dks-none">No settings</span>)}
            </>}
        </Focusable>
        {item.heroic && choices.length > 0 && <>
          <small style={{ marginTop: "8px" }}>
            Counts are from the source device. Existing manual matches and sync choices win.
            Collections only gain games, waiting for local shortcuts as needed.
            {!item.local_version && !sel.install_plugin && " Choices wait until Heroic Integration is installed."}
          </small>
          <Focusable className="dks-choices">
            {choices.map(key => {
              const chosen = sel.portable ?? [];
              return <DialogCheckbox key={key} controlled checked={chosen.includes(key)}
                label={`${HEROIC_LABELS[key]} (${item.portable_counts?.[key]})`}
                onChange={checked => update({ portable: checked ? [...chosen, key] : chosen.filter(k => k !== key) })}
              />;
            })}
          </Focusable>
        </>}
      </div>
    );
  };

  const source = backup ? `This device · ${backupVersionLabel(backup)}`
    : diff?.remote_device && diff.local_device
      ? `${diff.remote_device.display_name} → ${diff.local_device.display_name}` : "";
  const failure = progress?.status === "failed" ? progress.failure : undefined;
  const finished = progress?.status === "completed";
  const heading = failure ? describeFailure(failure).title
    : finished ? `${operation} complete`
    : lost ? `${operation} result unknown`
    : step === "select" ? `Choose what to ${operation.toLowerCase()}`
    : step === "review" ? `Review ${operation.toLowerCase()}` : `Applying ${operation.toLowerCase()}`;
  const ready = !loading && !!diff;
  const canReview = ready && planSummary.hasActions;
  const changed = DIFF_GROUP_ORDER.filter(g => g !== "identical" && g !== "local_only").flatMap(g => grouped[g]);

  return (
    <div className="dks">
      <Styles />
      <Focusable
        className="dks-wizard"
        flow-children="column"
        // Leaving undefined lets Steam handle B, which goes back to Decky Sync.
        onCancelButton={step === "review" ? () => setStep("select") : undefined}
        onCancelActionDescription={step === "review" ? "Edit Selection" : undefined}
        onSecondaryButton={step === "select" && canReview ? () => setStep("review") : undefined}
        onSecondaryActionDescription={step === "select" && canReview ? "Review Changes" : undefined}
        onOptionsButton={step === "select" && ready ? applyRecommendedAll : undefined}
        onOptionsActionDescription={step === "select" && ready ? "Recommended" : undefined}
      >
        <div className="dks-column" style={{ paddingBottom: "10px" }}>
          <div className="dks-eyebrow">{operation} / {step === "select" ? "1 of 2" : step === "review" ? "2 of 2" : failure || finished || lost ? "Result" : "Applying"}</div>
          <h2>{heading}</h2>
          {source && <small>{source}</small>}
        </div>

        {loading && <div className="dks-center"><InlineSpinner /> Comparing plugins and settings…</div>}

        {!loading && error && (
          <div className="dks-column">
            <div className="dks-notice is-error">
              <span>{error}</span>
              {!diff && remoteDeviceId && <DialogButton className="dks-button" onClick={loadDiff}>Retry</DialogButton>}
            </div>
          </div>
        )}

        {ready && step === "select" && <>
          <PluginList focus={focus}>
            {diff.hardware_mismatch && <div className="dks-info is-warn">
              <FiAlertTriangle size={17} />
              Hardware differs ({diff.remote_device?.hardware_product} → {diff.local_device?.hardware_product}).
              Hardware-sensitive plugins are unchecked by default.
            </div>}
            {changed.map(renderPluginRow)}
            {!changed.length && <div className="dks-empty">Plugins from this backup already match this device.</div>}
            {grouped.local_only.length > 0 && <>
              <div className="dks-group">Only on this device · Kept unless you remove them</div>
              {grouped.local_only.map(renderPluginRow)}
            </>}
            {grouped.identical.length > 0 && <>
              <DialogButton className="dks-button" style={{ margin: "10px 0" }} onClick={() => setShowIdentical(v => !v)}>
                {showIdentical ? "Hide" : "Show"} Matching Plugins ({grouped.identical.length})
              </DialogButton>
              {showIdentical && grouped.identical.map(renderPluginRow)}
            </>}
          </PluginList>
          <Focusable className="dks-column dks-plan" flow-children="row">
            <span>{planSummary.summaryText}</span>
            <DialogButton className="dks-button" onClick={planSummary.hasActions ? clearAllSelections : applyRecommendedAll}>
              {planSummary.hasActions ? "Uncheck All" : "Recommended"}
            </DialogButton>
            <DialogButton className="dks-button is-primary" disabled={!planSummary.hasActions} onClick={() => setStep("review")}>
              Review Changes <FiArrowRight size={16} />
            </DialogButton>
          </Focusable>
        </>}

        {ready && step === "review" && <>
          <div className="dks-column">
            {Object.values(selections).some(sel => sel.portable?.length) && <div className="dks-info is-warn">
              <FiAlertTriangle size={17} />
              Heroic Integration merges the selected choices after restart. Undo can cancel pending
              assignments but cannot reverse matches or Steam changes already applied.
            </div>}
            {planSummary.hardwareWarningSelectedCount > 0 && <div className="dks-info is-warn">
              <FiAlertTriangle size={17} />
              {plural(planSummary.hardwareWarningSelectedCount)} selected here may not suit this device’s hardware.
            </div>}
            <div className="dks-info">
              <FiShield size={18} color="#74ebbb" />
              <span>Decky Sync saves an offline copy of your current files for Undo and checks every download before
                Decky restarts.{backup && " Your vault history stays intact."}</span>
            </div>
          </div>
          <Focusable className="dks-column dks-scroll" flow-children="column">
            {items.map((item) => {
              const sel = selections[item.folder_name];
              if (!sel) return null;
              const actions = describeSelection(item, sel);
              if (!actions.length) return null;
              const risky = item.hardware_warning || sel.uninstall_local
                || (sel.install_plugin && installAction(item) === "Downgrade")
                || (sel.import_settings && (item.settings_unreadable
                  || (item.settings_complete && item.settings_diff.removed.length > 0)));
              // Focusable rows let a controller scroll through a long plan.
              return <Focusable key={item.folder_name} className="dks-review" onActivate={() => {}} onOKActionDescription={null}>
                <strong>{item.display_name}</strong>
                <span className={risky ? "is-warn" : ""}>
                  {item.hardware_warning && <div>Different hardware</div>}
                  {actions.map(action => <div key={action}>{action}</div>)}
                </span>
              </Focusable>;
            })}
          </Focusable>
          <Focusable className="dks-column dks-plan" flow-children="row">
            <span>{planSummary.summaryText}</span>
            <DialogButton className="dks-button" onClick={() => setStep("select")}>Edit Selection</DialogButton>
            <DialogButton className="dks-button is-primary" onClick={handleConfirmApply}>
              {operation} &amp; Restart Decky
            </DialogButton>
          </Focusable>
        </>}

        {step === "apply" && (
          <div className="dks-column">
            {failure ? <div className="dks-notice is-error">
              <FiAlertTriangle size={22} /><span>{describeFailure(failure).detail}</span>
            </div>
            : finished ? <div className="dks-info is-ok">
              <FiCheckCircle size={17} />
              {progress.restart_scheduled
                ? "Decky Loader is restarting now. You will see a confirmation shortly."
                : "Restart Decky Loader to load the changes."}
            </div>
            : lost ? <div className="dks-info is-warn">
              <FiAlertTriangle size={17} />
              Decky Sync stopped responding. Decky Loader may be restarting. Open Decky Sync again to see the result.
            </div>
            : <>
              <ProgressBarWithInfo
                nProgress={progress?.percent ?? 0}
                nTransitionSec={0.25}
                sOperationText={progress?.message || "Staging downloads and settings..."}
              />
              <small style={{ margin: "14px 0" }}>
                Leaving this screen does not stop the {operation.toLowerCase()}. Follow it from Decky Sync.
              </small>
            </>}
            <Focusable className="dks-actions" flow-children="row">
              {!failure ? <DialogButton className="dks-button" onClick={() => Navigation.NavigateBack()}>
                {finished || lost ? "Done" : "Continue in Background"}
              </DialogButton>
              : failure.outcome === "recovery" ? <DialogButton className="dks-button" onClick={() => Navigation.NavigateBack()}>Done</DialogButton>
              : failure.stale ? <DialogButton className="dks-button is-primary" onClick={() => closeFailure(() => {
                setProgress(null);
                setStep("select");
                void loadDiff();
              })}>Reload Comparison</DialogButton>
              : <DialogButton className="dks-button is-primary" onClick={() => closeFailure(() => {
                setProgress(null);
                setStep("review");
              })}>Back to Review</DialogButton>}
            </Focusable>
          </div>
        )}
      </Focusable>
    </div>
  );
};
