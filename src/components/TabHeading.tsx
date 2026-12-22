import React from "react";
import { InlineSpinner } from "./InlineSpinner";

/** Shows work in progress beside the title, so the rows below never move. */
export const TabHeading: React.FC<{ title: string; detail?: string; working: string }> = ({ title, detail, working }) => (
  <div style={{ marginBottom: "12px" }}>
    <div className="dks-tabhead">
      <h2>{title}</h2>
      {working && <span className="dks-line is-info" role="status"><InlineSpinner /> {working}</span>}
    </div>
    {detail && <small>{detail}</small>}
  </div>
);
