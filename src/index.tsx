import React from "react";
import { definePlugin, routerHook, toaster } from "@decky/api";
import { staticClasses } from "@decky/ui";
import { FaSyncAlt } from "react-icons/fa";
import { acknowledgePullReceipt, getStatus, PULL_WIZARD_ROUTE } from "./api";
import { PullWizardPage } from "./components/PullWizardPage";
import { QuickAccessPanel } from "./components/QuickAccessPanel";

export default definePlugin(() => {
  routerHook.addRoute(PULL_WIZARD_ROUTE, () => <PullWizardPage />);

  getStatus()
    .then((status) => {
      const receipt = status.pending_receipt;
      if (!receipt) {
        return;
      }
      const body =
        receipt.action === "rollback"
          ? `Restored ${receipt.restored_plugins ?? 0} plugins and ${
              receipt.restored_settings ?? 0
            } settings from offline backup.`
          : `Installed ${receipt.installed_plugins?.length ?? 0} plugins and imported ${
              receipt.imported_settings?.length ?? 0
            } settings from ${receipt.source_display_name || receipt.source_device_id}.` +
            (receipt.heroic_choices?.length ? " Heroic choices queued for import." : "");

      toaster.toast({
        title: receipt.action === "rollback" ? "Decky Sync Rollback Complete" : "Decky Sync Import Complete",
        body,
        duration: 6000,
      });
      acknowledgePullReceipt().catch(() => {});
    })
    .catch(() => {});

  return {
    name: "Decky Sync",
    titleView: <div className={staticClasses.Title}>Decky Sync</div>,
    content: <QuickAccessPanel />,
    icon: <FaSyncAlt />,
    onDismount() {
      routerHook.removeRoute(PULL_WIZARD_ROUTE);
    },
  };
});
