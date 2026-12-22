import React from "react";
import { DialogButton } from "@decky/ui";
import { FiChevronRight } from "react-icons/fi";

interface Props {
  icon: React.ReactNode;
  title: string;
  detail?: React.ReactNode;
  end?: string;
  /** Footer hint for the A button. */
  action?: string;
  disabled?: boolean;
  onClick: () => void;
}

export const Entry: React.FC<Props> = ({ icon, title, detail, end, action = "Select", disabled, onClick }) => (
  // A natively disabled button can lose controller focus, so ignore presses instead.
  <DialogButton className="dks-entry" aria-disabled={!!disabled} onClick={() => { if (!disabled) onClick(); }}
    onOKActionDescription={disabled ? undefined : action}>
    <span className="dks-tile">{icon}</span>
    <span className="dks-grow"><div>{title}</div>{detail && <small>{detail}</small>}</span>
    <span className="dks-end">{end}<FiChevronRight size={18} /></span>
  </DialogButton>
);
