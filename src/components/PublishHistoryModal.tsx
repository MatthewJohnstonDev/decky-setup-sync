import React from "react";
import { DialogButton, ModalRoot } from "@decky/ui";
import { FaHistory } from "react-icons/fa";
import type { MasterStatus } from "../types";
import { formatRelativeTime } from "../utils/syncHelpers";

interface PublishHistoryModalProps {
  closeModal?: () => void;
  masterStatus: MasterStatus | null;
}

export const PublishHistoryModal: React.FC<PublishHistoryModalProps> = ({
  closeModal,
  masterStatus,
}) => {
  const entries = masterStatus?.publish_log || [];

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "460px", maxWidth: "620px" }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "8px",
            fontSize: "19px",
            fontWeight: 700,
            marginBottom: "6px",
          }}
        >
          <FaHistory size={16} color="#66c0f4" /> Shared Master Publish Log
        </div>
        <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "12px" }}>
          Current revision: <strong>Rev {masterStatus?.revision ?? 0}</strong> · Your
          device synced: <strong>Rev {masterStatus?.local_rev ?? 0}</strong>
        </div>

        <div
          style={{
            maxHeight: "340px",
            overflowY: "auto",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "6px",
            padding: "8px",
            marginBottom: "14px",
          }}
        >
          {entries.length === 0 ? (
            <div style={{ padding: "18px", textAlign: "center", fontSize: "13px", color: "#9ca3af" }}>
              No publishes recorded yet. Publish from this device to initialize Shared Master.
            </div>
          ) : (
            entries.map((entry) => (
              <div
                key={`${entry.revision}-${entry.published_at}`}
                style={{
                  padding: "8px 10px",
                  borderBottom: "1px solid rgba(255,255,255,0.06)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "12px",
                  fontSize: "12px",
                }}
              >
                <div>
                  <div style={{ fontWeight: 700, color: "#ffffff" }}>
                    Rev {entry.revision} · {entry.display_name || entry.device_id}
                  </div>
                  <div style={{ color: "#9eb4c8", fontSize: "11px" }}>
                    {entry.summary}
                  </div>
                </div>
                <div style={{ textAlign: "right", flexShrink: 0, color: "#9ca3af", fontSize: "11px" }}>
                  <div>{formatRelativeTime(entry.published_at)}</div>
                  <div style={{ fontSize: "10px", opacity: 0.75 }}>{entry.mode}</div>
                </div>
              </div>
            ))
          )}
        </div>

        <DialogButton onClick={closeModal} style={{ width: "100%" }}>
          Close
        </DialogButton>
      </div>
    </ModalRoot>
  );
};
