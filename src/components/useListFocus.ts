import { FocusEvent, useEffect, useRef } from "react";
import { findFocus, ListFocus, recordFocus } from "../utils/listFocus";

/** Return to the same control after Steam unmounts a list. Rows need a data-row attribute. */
export function useListFocus(focus: ListFocus) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!focus.row) return;
    const wanted = { ...focus };
    // Steam focuses the first control when a page mounts. Move after it has.
    const timer = window.setTimeout(() => {
      const control = ref.current && findFocus(wanted, ref.current);
      (control as HTMLElement | undefined)?.focus();
    }, 100);
    return () => window.clearTimeout(timer);
  }, [focus]);
  return { ref, onFocus: (event: FocusEvent<HTMLElement>) => recordFocus(focus, event.target) };
}
