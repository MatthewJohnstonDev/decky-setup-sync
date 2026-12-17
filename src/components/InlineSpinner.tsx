import React from "react";
import { Spinner } from "@decky/ui";

/** Steam's spinner SVG has no intrinsic size and otherwise grows to fill its container. */
export const InlineSpinner: React.FC = () => (
  <Spinner style={{ width: "20px", height: "20px", flexShrink: 0 }} />
);
