import React from "react";
import { addEventListener, definePlugin, removeEventListener, routerHook, toaster } from "@decky/api";
import { getGamepadNavigationTrees, SideMenu, staticClasses } from "@decky/ui";
import { FaSyncAlt } from "react-icons/fa";
import { acknowledgePullReceipt, getStatus, DASHBOARD_ROUTE, PULL_WIZARD_ROUTE, pullWizardState, quickAccessClosed, submitAutomaticHeroic } from "./api";
import { PullWizardPage } from "./components/PullWizardPage";
import { Dashboard } from "./components/Dashboard";
import { createSyncSession } from "./components/useSync";
import { QuickAccessPanel } from "./components/QuickAccessPanel";
import type { PluginStatus } from "./types";
import { watchQuickAccess } from "./utils/quickAccess";

function quickAccessDocument(): Document | undefined {
  const trees: { id: string; Root?: { Element?: Element } }[] = getGamepadNavigationTrees?.() ?? [];
  const doc = trees.find((tree) => tree.id === "QuickAccess-NA")?.Root?.Element?.ownerDocument;
  return doc && doc !== document && doc.title !== "SP" ? doc : undefined;
}

function quickAccessOpen(): boolean | undefined {
  const store = window.SteamUIStore?.WindowStore?.GamepadUIMainWindowInstance?.MenuStore;
  const menu = store?.GetOpenSideMenu?.();
  const qam = SideMenu?.QuickAccess ?? 2;
  return menu === undefined ? store?.IsSideMenuVisible?.(qam) : menu === qam;
}

export default definePlugin(() => {
  routerHook.addRoute(PULL_WIZARD_ROUTE, () => <PullWizardPage />);

  let disposed = false;
  let stopWatching: (() => void) | undefined;
  const configureHook = (status: PluginStatus) => {
    if (disposed) return;
    const { enabled, trigger } = status.automatic;
    if (enabled && trigger !== "schedule" && status.authenticated && status.repo_configured) {
      stopWatching ??= watchQuickAccess(quickAccessDocument, quickAccessOpen, () => {
        quickAccessClosed().catch(() => {});
      });
    } else {
      stopWatching?.();
      stopWatching = undefined;
    }
  };

  const session = createSyncSession(configureHook);
  routerHook.addRoute(DASHBOARD_ROUTE, () => <Dashboard session={session} />);

  const heroic = addEventListener<[string]>("automatic_heroic", (id) => {
    submitAutomaticHeroic(id).catch(() => {});
  });
  const notice = addEventListener<[string]>("automatic_notice", (body) => {
    toaster.toast({ title: "Decky Sync", body, duration: 6000 });
  });
  const failed = addEventListener<[string]>("import_failed", (operation) => {
    void session.refresh();
    if (pullWizardState.applying) return;
    const name = operation === "restore" ? "Restore" : "Import";
    toaster.toast({ title: `Decky Sync ${name} Failed`, body: "Open Decky Sync for details.", duration: 6000 });
  });

  getStatus()
    .then((status) => {
      configureHook(status);
      const receipt = status.pending_receipt;
      if (!receipt) {
        return;
      }
      const source = receipt.source_revision
        ? `backup ${receipt.source_revision.slice(0, 8)}`
        : receipt.source_display_name || receipt.source_device_id;
      const body =
        receipt.action === "rollback"
          ? `Restored ${receipt.restored_plugins ?? 0} plugins and ${
              receipt.restored_settings ?? 0
            } settings from offline backup.`
          : `Installed ${receipt.installed_plugins?.length ?? 0} plugins and imported ${
              receipt.imported_settings?.length ?? 0
            } settings from ${source}.` +
            (receipt.heroic_choices?.length ? " Heroic choices queued for import." : "");

      toaster.toast({
        title: receipt.action === "rollback" ? "Decky Sync Rollback Complete"
          : receipt.source_revision ? "Decky Sync Restore Complete" : "Decky Sync Import Complete",
        body,
        duration: 6000,
      });
      acknowledgePullReceipt().catch(() => {});
    })
    .catch(() => {});

  return {
    name: "Decky Sync",
    titleView: <div className={staticClasses.Title}>Decky Sync</div>,
    content: <QuickAccessPanel session={session} />,
    icon: <FaSyncAlt />,
    onDismount() {
      disposed = true;
      stopWatching?.();
      removeEventListener("automatic_heroic", heroic);
      removeEventListener("automatic_notice", notice);
      removeEventListener("import_failed", failed);
      routerHook.removeRoute(DASHBOARD_ROUTE);
      routerHook.removeRoute(PULL_WIZARD_ROUTE);
    },
  };
});
