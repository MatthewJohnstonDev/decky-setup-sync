// Keep the listener alive across Decky panel and tab unmounts. Quick Access can
// have its own browser window or be embedded in the main Steam window.
export function watchQuickAccess(
  findDocument: () => Document | undefined,
  isOpen: () => boolean | undefined,
  onClose: () => void,
): () => void {
  let doc: Document | undefined;
  let open = false;
  let pending: ReturnType<typeof setTimeout> | undefined;

  function observe(visible: boolean | undefined) {
    if (visible === undefined || visible === open) return;
    open = visible;
    clearTimeout(pending);
    if (!open) {
      // Let other plugins flush their settings. A quick reopen cancels this close.
      pending = setTimeout(() => {
        refresh();
        if (!open) onClose();
      }, 3000);
    }
  }

  const visibilityChanged = () => {
    if (doc) observe(!doc.hidden);
  };

  function refresh() {
    try {
      const next = findDocument();
      if (next !== doc) {
        doc?.removeEventListener("visibilitychange", visibilityChanged);
        doc = next;
        doc?.addEventListener("visibilitychange", visibilityChanged);
      }
    } catch {
      // The navigation tree may be unavailable while Steam replaces a window.
    }
    try {
      observe(isOpen() ?? (doc ? !doc.hidden : undefined));
    } catch {
      // Leave the visibility listener active if the Steam menu store is unavailable.
    }
  }

  refresh();
  const timer = setInterval(refresh, 300);
  return () => {
    clearInterval(timer);
    clearTimeout(pending);
    doc?.removeEventListener("visibilitychange", visibilityChanged);
  };
}
