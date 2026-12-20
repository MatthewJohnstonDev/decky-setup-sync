import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  DialogButton,
  DialogCheckbox,
  Focusable,
  NavEntryPositionPreferences,
  Navigation,
  ProgressBarWithInfo,
} from "@decky/ui";
import {
  FaArrowLeft,
  FaCheckCircle,
  FaCloudDownloadAlt,
  FaExclamationTriangle,
  FaShieldAlt,
} from "react-icons/fa";
import { computeDiff, getPullProgress, pullWizardState, startPull } from "../api";
import type { DeviceDiffResponse, DiffItem, HeroicChoice, PullProgress, PullSelection } from "../types";
import {
  backupVersionLabel,
  buildDefaultSelections,
  DIFF_GROUP_ORDER,
  HEROIC_LABELS,
  formatRelativeTime,
  formatSettingsDiffDetails,
  getStatusColor,
  getStatusLabel,
  groupDiffItems,
  summarizePullPlan,
} from "../utils/syncHelpers";
import { InlineSpinner } from "./InlineSpinner";

type WizardStep = "select" | "review" | "apply";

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

  const loadDiff = useCallback(async () => {
    if (!remoteDeviceId) {
      setError("No remote device selected. Open Decky Sync in Quick Access first.");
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
    if (step !== "apply") {
      return;
    }
    let cancelled = false;
    const interval = setInterval(async () => {
      if (cancelled) {
        return;
      }
      try {
        const p = await getPullProgress();
        if (!cancelled) {
          setProgress(p);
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
  }, [step]);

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
      const current = prev[folderName] || {
        folder_name: folderName,
        install_plugin: false,
        import_settings: false,
        uninstall_local: false,
      };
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
      empty[item.folder_name] = {
        folder_name: item.folder_name,
        install_plugin: false,
        import_settings: false,
        uninstall_local: false,
      };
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
    setError("");
    setStep("apply");
    try {
      const res = await startPull(remoteDeviceId, chosen, true, backup?.revision);
      if (!res.ok) {
        throw new Error(res.error || `Failed to start ${operation.toLowerCase()}.`);
      }
    } catch (err) {
      setError(String(err));
      setStep("review");
    }
  };

  const renderPluginRow = (item: DiffItem) => {
    const sel = selections[item.folder_name] || {
      folder_name: item.folder_name,
      install_plugin: false,
      import_settings: false,
      uninstall_local: false,
    };
    const badgeColor = getStatusColor(item.status);
    const version = `${backup ? "Backup" : "Remote"} v${item.remote_version}`;
    const versionText =
      item.status === "missing_locally"
        ? version
        : item.status === "local_only"
        ? `Local v${item.local_version}`
        : `Local v${item.local_version} → ${version}`;

    return (
      <div
        key={item.folder_name}
        style={{
          background: "rgba(255,255,255,0.04)",
          border: "1px solid rgba(255,255,255,0.08)",
          borderRadius: "8px",
          padding: "12px 14px",
          marginBottom: "10px",
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: "8px",
            marginBottom: "8px",
          }}
        >
          <div>
            <span style={{ fontSize: "16px", fontWeight: 700, marginRight: "10px" }}>
              {item.display_name}
            </span>
            <span
              style={{
                fontSize: "11px",
                fontWeight: 600,
                color: badgeColor,
                background: "rgba(255,255,255,0.07)",
                padding: "2px 8px",
                borderRadius: "999px",
                marginRight: "8px",
              }}
            >
              {getStatusLabel(item.status)}
            </span>
            <span style={{ fontSize: "11px", color: "#9ca3af" }}>
              {item.source_type === "store" ? "Store" : "Sideloaded"}
              {item.requires_root ? " · Root" : ""}
              {` · ${versionText}`}
            </span>
          </div>

          <div style={{ fontSize: "12px", color: "#b8c6d1" }}>
            {formatSettingsDiffDetails(item)}
          </div>
        </div>

        {!item.can_install && item.status !== "local_only" && (
          <div style={{ color: "#fde68a", fontSize: "12px", marginBottom: "8px" }}>
            {item.source_type === "store"
              ? backup
                ? "This version has no verified Store download. You can still restore available settings."
                : "Install unavailable. Back up the source device again to refresh the Store link and checksum."
              : "This backup has no plugin ZIP. Install the plugin manually."}
          </div>
        )}

        {item.hardware_warning && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "8px",
              fontSize: "12px",
              color: "#fde68a",
              background: "rgba(245, 158, 11, 0.14)",
              border: "1px solid rgba(245, 158, 11, 0.35)",
              padding: "6px 10px",
              borderRadius: "6px",
              marginBottom: "8px",
            }}
          >
            <FaExclamationTriangle size={12} /> Hardware-sensitive plugin (
            {diff?.remote_device?.hardware_product} → {diff?.local_device?.hardware_product}
            ): unchecked by default.
          </div>
        )}

        <Focusable
          flow-children="row"
          navEntryPreferPosition={NavEntryPositionPreferences.MAINTAIN_X}
          style={{ display: "flex", gap: "18px", flexWrap: "wrap", alignItems: "center" }}
        >
          {item.status !== "local_only" ? (
            <>
              <div style={{ minWidth: "220px" }}>
                <DialogCheckbox
                  controlled
                  checked={sel.install_plugin}
                  disabled={!item.can_install}
                  label={
                    item.status === "missing_locally"
                      ? "Install Plugin"
                      : "Install / Match Version"
                  }
                  onChange={(checked) =>
                    updateSelection(item.folder_name, { install_plugin: checked })
                  }
                />
              </div>
              {!item.heroic && <div style={{ minWidth: "220px" }}>
                <DialogCheckbox
                  controlled
                  checked={sel.import_settings}
                  disabled={!item.has_remote_settings}
                  label={backup ? "Restore Settings" : "Import Settings"}
                  onChange={(checked) =>
                    updateSelection(item.folder_name, { import_settings: checked })
                  }
                />
              </div>}
            </>
          ) : (
            <div style={{ minWidth: "260px" }}>
              <DialogCheckbox
                controlled
                checked={sel.uninstall_local}
                label="Remove Local-Only Plugin (Optional)"
                onChange={(checked) =>
                  updateSelection(item.folder_name, { uninstall_local: checked })
                }
              />
            </div>
          )}
        </Focusable>
        {item.heroic && Object.keys(item.portable_counts ?? {}).length > 0 && (
          <div style={{ marginTop: "8px" }}>
            <div style={{ color: "#b8c6d1", fontSize: "13px" }}>
              Counts are from the source device. Existing manual matches and sync choices win.
              Collections only gain games, waiting for local shortcuts as needed.
              {!item.local_version && !sel.install_plugin && " Choices wait until Heroic Integration is installed."}
            </div>
            {(Object.keys(HEROIC_LABELS) as HeroicChoice[]).map(key => {
              const count = item.portable_counts?.[key];
              const chosen = sel.portable ?? [];
              return count ? (
                <DialogCheckbox key={key} controlled checked={chosen.includes(key)}
                  label={`${HEROIC_LABELS[key]} (${count})`}
                  onChange={checked => updateSelection(item.folder_name, {
                    portable: checked ? [...chosen, key] : chosen.filter(k => k !== key),
                  })}
                />
              ) : null;
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <div
      style={{
        position: "absolute",
        top: 0,
        left: 0,
        right: 0,
        bottom: "48px",
        overflowY: "auto",
        overflowX: "hidden",
        scrollPaddingTop: "60px",
        scrollPaddingBottom: "32px",
        padding: "54px 28px 36px",
        boxSizing: "border-box",
        color: "#ffffff",
      }}
    >
      {/* Top Header */}
      <Focusable
        flow-children="row"
        navEntryPreferPosition={NavEntryPositionPreferences.MAINTAIN_X}
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "16px",
          gap: "12px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          <DialogButton
            onClick={() => Navigation.NavigateBack()}
            style={{
              width: "auto",
              minWidth: "90px",
              padding: "8px 14px",
              display: "inline-flex",
              alignItems: "center",
              gap: "8px",
            }}
          >
            <FaArrowLeft size={12} /> Back
          </DialogButton>
          <FaCloudDownloadAlt color="#66c0f4" size={22} />
          <div>
            <div style={{ fontSize: "22px", fontWeight: 800 }}>
              Decky Sync — {operation} Wizard
            </div>
            {backup ? (
              <div style={{ fontSize: "12px", color: "#b8c6d1" }}>
                This device · {backupVersionLabel(backup)}
              </div>
            ) : diff?.remote_device && diff?.local_device && (
              <div style={{ fontSize: "12px", color: "#b8c6d1" }}>
                From <strong>{diff.remote_device.display_name}</strong> (
                {diff.remote_device.hardware_product} ·{" "}
                {formatRelativeTime(diff.remote_device.last_pushed_at)}) →{" "}
                <strong>{diff.local_device.display_name}</strong> (
                {diff.local_device.hardware_product})
              </div>
            )}
          </div>
        </div>

        <div style={{ fontSize: "12px", color: "#9ca3af" }}>
          Step {step === "select" ? "1 / 3: Select" : step === "review" ? "2 / 3: Review" : "3 / 3: Apply"}
        </div>
      </Focusable>

      {loading && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "12px",
            padding: "40px 0",
            justifyContent: "center",
          }}
        >
          <InlineSpinner /> Fetching device backup &amp; computing diff...
        </div>
      )}

      {!loading && error && (
        <div
          style={{
            background: "rgba(239, 68, 68, 0.16)",
            border: "1px solid rgba(239, 68, 68, 0.45)",
            padding: "14px",
            borderRadius: "8px",
            marginBottom: "14px",
          }}
        >
          <div style={{ fontWeight: 700, marginBottom: "6px" }}>{operation} Error</div>
          <div style={{ fontSize: "13px" }}>{error}</div>
        </div>
      )}

      {!loading && diff && step === "select" && (
        <>
          {diff.hardware_mismatch && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "10px",
                background: "rgba(245, 158, 11, 0.15)",
                border: "1px solid rgba(245, 158, 11, 0.4)",
                padding: "10px 14px",
                borderRadius: "8px",
                marginBottom: "14px",
                fontSize: "13px",
              }}
            >
              <FaExclamationTriangle color="#fbbf24" />
              <span>
                Hardware differs ({diff.remote_device?.hardware_product} vs{" "}
                {diff.local_device?.hardware_product}). Hardware-sensitive plugins are
                unchecked by default for safety.
              </span>
            </div>
          )}

          {/* Action Bar */}
          <Focusable
            flow-children="row"
            navEntryPreferPosition={NavEntryPositionPreferences.MAINTAIN_X}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "10px",
              marginBottom: "16px",
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", gap: "8px" }}>
              <DialogButton
                onClick={applyRecommendedAll}
                style={{ width: "auto", padding: "8px 14px" }}
              >
                Recommended Defaults
              </DialogButton>
              <DialogButton
                onClick={clearAllSelections}
                style={{ width: "auto", padding: "8px 14px" }}
              >
                Uncheck All
              </DialogButton>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
              <span style={{ fontSize: "12px", color: "#c6d4df" }}>
                {planSummary.summaryText}
              </span>
              <DialogButton
                disabled={!planSummary.hasActions}
                onClick={() => setStep("review")}
                style={{ width: "auto", minWidth: "150px", padding: "8px 16px" }}
              >
                Review Changes →
              </DialogButton>
            </div>
          </Focusable>

          {DIFF_GROUP_ORDER.map((groupStatus) => {
            const list = grouped[groupStatus];
            if (list.length === 0) {
              return null;
            }
            if (groupStatus === "identical") {
              return (
                <div key={groupStatus} style={{ marginTop: "14px" }}>
                  <DialogButton
                    onClick={() => setShowIdentical((v) => !v)}
                    style={{ width: "auto", padding: "6px 14px", marginBottom: "8px" }}
                  >
                    {showIdentical ? "Hide" : "Show"} Identical ({list.length})
                  </DialogButton>
                  {showIdentical && list.map(renderPluginRow)}
                </div>
              );
            }
            return (
              <div key={groupStatus} style={{ marginBottom: "16px" }}>
                <div
                  style={{
                    fontSize: "14px",
                    fontWeight: 700,
                    color: getStatusColor(groupStatus),
                    marginBottom: "8px",
                    textTransform: "uppercase",
                    letterSpacing: "0.6px",
                  }}
                >
                  {getStatusLabel(groupStatus)} ({list.length})
                </div>
                {list.map(renderPluginRow)}
              </div>
            );
          })}
        </>
      )}

      {!loading && diff && step === "review" && (
        <div
          style={{
            background: "rgba(255,255,255,0.04)",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "10px",
            padding: "18px",
          }}
        >
          <div style={{ fontSize: "18px", fontWeight: 700, marginBottom: "8px" }}>
            Review {operation} Plan
          </div>
          {backup && (
            <p style={{ fontSize: "14px" }}>
              Restore locally from <strong>{backupVersionLabel(backup)}</strong>. Your vault history
              stays intact. Use Undo Last Import or Restore to recover the previous local files.
            </p>
          )}
          <div style={{ fontSize: "14px", color: "#c6d4df", marginBottom: "14px" }}>
            {planSummary.summaryText}
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "10px",
              background: "rgba(74, 222, 128, 0.12)",
              border: "1px solid rgba(74, 222, 128, 0.35)",
              padding: "10px 12px",
              borderRadius: "8px",
              fontSize: "12px",
              marginBottom: "14px",
            }}
          >
            <FaShieldAlt color="#4ade80" />
            <span>
              An offline rollback snapshot (<code>local-rollback.tar.gz</code>) will be
              saved automatically before modifying <code>$DECKY_HOME</code>. All
              downloads &amp; SHA-256 checks finish before Decky Loader restarts.
            </span>
          </div>

          <div style={{ marginBottom: "16px", fontSize: "13px" }}>
            {Object.values(selections).some(sel => sel.portable?.length) && (
              <p style={{ color: "#fde68a" }}>
                Heroic Integration merges the selected choices after restart. Undo can cancel pending
                assignments but cannot reverse matches or Steam changes already applied.
              </p>
            )}
            {items.map((item) => {
              const sel = selections[item.folder_name];
              if (!sel || (!sel.install_plugin && !sel.import_settings && !sel.uninstall_local && !sel.portable?.length)) {
                return null;
              }
              const actions: string[] = [];
              if (sel.install_plugin) {
                actions.push(`Install v${item.remote_version}${item.requires_root ? " (root)" : ""}`);
              }
              if (sel.import_settings) {
                actions.push("Overwrite settings/");
              }
              if (sel.portable?.length) {
                actions.push("Queue for Heroic Integration: " + sel.portable.map(k => HEROIC_LABELS[k]).join(", "));
              }
              if (sel.uninstall_local) {
                actions.push("Remove local plugin");
              }
              return (
                <div
                  key={item.folder_name}
                  style={{
                    padding: "6px 0",
                    borderBottom: "1px solid rgba(255,255,255,0.06)",
                    display: "flex",
                    justifyContent: "space-between",
                  }}
                >
                  <strong>{item.display_name}</strong>
                  <span style={{ color: "#93c5fd", maxWidth: "70%" }}>{actions.join(" + ")}</span>
                </div>
              );
            })}
          </div>

          <Focusable
            flow-children="row"
            style={{ display: "flex", gap: "12px" }}
          >
            <DialogButton onClick={() => setStep("select")} style={{ flex: 1 }}>
              ← Back to Selection
            </DialogButton>
            <DialogButton onClick={handleConfirmApply} style={{ flex: 2 }}>
              {backup ? "Restore" : "Apply"} &amp; Restart Decky Loader
            </DialogButton>
          </Focusable>
        </div>
      )}

      {step === "apply" && (
        <div
          style={{
            background: "rgba(255,255,255,0.04)",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "10px",
            padding: "22px",
          }}
        >
          <div style={{ fontSize: "18px", fontWeight: 700, marginBottom: "12px" }}>
            Applying {operation} Plan
          </div>
          <ProgressBarWithInfo
            nProgress={progress?.percent ?? 0}
            nTransitionSec={0.25}
            sOperationText={progress?.message || "Staging downloads and settings..."}
          />
          {progress?.status === "completed" && (
            <div
              style={{
                marginTop: "14px",
                display: "flex",
                alignItems: "center",
                gap: "8px",
                color: "#4ade80",
                fontSize: "14px",
              }}
            >
              <FaCheckCircle />{" "}
              {progress.restart_scheduled
                ? "Decky Loader is restarting now. You will see a confirmation toast shortly."
                : `${operation} complete. Restart Decky Loader manually.`}
            </div>
          )}
          {progress?.status === "failed" && (
            <div style={{ marginTop: "14px", color: "#fca5a5", fontSize: "13px" }}>
              {operation} failed. {progress.error}
              <div style={{ marginTop: "10px" }}>
                <DialogButton onClick={() => setStep("review")}>
                  Back to Review
                </DialogButton>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
