import React, { useEffect, useState } from "react";
import {
  DialogButton,
  Dropdown,
  Focusable,
  ModalRoot,
  Spinner,
  TextField,
} from "@decky/ui";
import { QRCodeSVG } from "qrcode.react";
import { FaCheckCircle, FaKey, FaLock, FaQrcode } from "react-icons/fa";
import {
  listPrivateRepos,
  pollDeviceAuth,
  savePatAuth,
  setupRepository,
  startDeviceAuth,
} from "../api";
import type { GitHubPrivateRepo, PluginStatus } from "../types";

interface AuthModalProps {
  closeModal?: () => void;
  initialStatus: PluginStatus;
  onUpdated: (nextStatus: PluginStatus) => void;
}

export const AuthModal: React.FC<AuthModalProps> = ({
  closeModal,
  initialStatus,
  onUpdated,
}) => {
  const [status, setStatus] = useState<PluginStatus>(initialStatus);
  const [authTab, setAuthTab] = useState<"qr" | "pat">("qr");
  const [clientId, setClientId] = useState<string>(initialStatus.oauth_client_id || "");
  const [patToken, setPatToken] = useState<string>("");

  const [deviceCode, setDeviceCode] = useState<string>("");
  const [userCode, setUserCode] = useState<string>("");
  const [verificationUri, setVerificationUri] = useState<string>("");
  const [pollIntervalSec, setPollIntervalSec] = useState<number>(5);
  const [polling, setPolling] = useState<boolean>(false);

  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");

  const [privateRepos, setPrivateRepos] = useState<GitHubPrivateRepo[]>([]);
  const [selectedRepoFullName, setSelectedRepoFullName] = useState<string>(
    initialStatus.repo_owner && initialStatus.repo_name
      ? `${initialStatus.repo_owner}/${initialStatus.repo_name}`
      : ""
  );
  const [newRepoName, setNewRepoName] = useState<string>(
    initialStatus.repo_name || "decky-sync-vault"
  );

  const loadRepos = async () => {
    const res = await listPrivateRepos();
    if (res.ok) {
      setPrivateRepos(res.repos);
      if (!selectedRepoFullName && res.repos.length > 0) {
        const match = res.repos.find((r) => r.name === "decky-sync-vault") || res.repos[0];
        setSelectedRepoFullName(match.full_name);
      }
    }
  };

  useEffect(() => {
    if (status.authenticated) {
      loadRepos();
    }
  }, [status.authenticated]);

  useEffect(() => {
    if (!polling || !deviceCode) {
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      if (cancelled) {
        return;
      }
      const res = await pollDeviceAuth(clientId, deviceCode);
      if (cancelled) {
        return;
      }
      if (res.status === "authorized" && res.plugin_status) {
        setPolling(false);
        setStatus(res.plugin_status);
        setNotice(`Signed in as ${res.username}`);
        onUpdated(res.plugin_status);
      } else if (res.status === "slow_down") {
        setPollIntervalSec((prev) => Math.max(prev + 2, res.interval || 10));
      } else if (res.status === "pending") {
        setPollIntervalSec(res.interval || 5);
      } else {
        setPolling(false);
        setError(res.message || res.error || "GitHub login failed.");
      }
    }, pollIntervalSec * 1000);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [polling, deviceCode, pollIntervalSec, clientId]);

  const handleStartDeviceFlow = async () => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const res = await startDeviceAuth(clientId);
      if (!res.ok || !res.device_code || !res.user_code) {
        setError(res.error || "Could not start GitHub Device Flow.");
        return;
      }
      setDeviceCode(res.device_code);
      setUserCode(res.user_code);
      setVerificationUri(res.verification_uri || "https://github.com/login/device");
      setPollIntervalSec(res.interval || 5);
      setPolling(true);
    } finally {
      setBusy(false);
    }
  };

  const handleSavePat = async () => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const res = await savePatAuth(patToken);
      if (!res.ok || !res.plugin_status) {
        setError(res.error || "Failed to verify GitHub token.");
        return;
      }
      setStatus(res.plugin_status);
      setNotice(`Signed in as ${res.username}`);
      onUpdated(res.plugin_status);
    } finally {
      setBusy(false);
    }
  };

  const handleCreateOrLinkDefault = async () => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const target = newRepoName.trim() || "decky-sync-vault";
      const res = await setupRepository(target, "", true);
      if (!res.ok || !res.plugin_status) {
        setError(res.error || "Failed to link private repository.");
        return;
      }
      setStatus(res.plugin_status);
      onUpdated(res.plugin_status);
      setNotice(
        res.repo?.created
          ? `Created & linked private repo ${res.repo.owner}/${res.repo.name}`
          : `Linked private repo ${res.repo?.owner}/${res.repo?.name}`
      );
      await loadRepos();
    } finally {
      setBusy(false);
    }
  };

  const handleLinkExistingRepo = async () => {
    if (!selectedRepoFullName.includes("/")) {
      return;
    }
    const [owner, name] = selectedRepoFullName.split("/", 2);
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const res = await setupRepository(name, owner, false);
      if (!res.ok || !res.plugin_status) {
        setError(res.error || "Failed to verify private repository.");
        return;
      }
      setStatus(res.plugin_status);
      onUpdated(res.plugin_status);
      setNotice(`Linked private repo ${owner}/${name}`);
    } finally {
      setBusy(false);
    }
  };

  const qrValue =
    verificationUri && userCode
      ? verificationUri
      : "";

  return (
    <ModalRoot onCancel={closeModal} closeModal={closeModal}>
      <div style={{ padding: "8px 4px", minWidth: "480px", maxWidth: "620px" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "12px",
          }}
        >
          <div style={{ fontSize: "20px", fontWeight: 700 }}>
            Connect GitHub Private Vault
          </div>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              fontSize: "12px",
              color: "#4ade80",
              background: "rgba(74, 222, 128, 0.12)",
              padding: "4px 10px",
              borderRadius: "999px",
            }}
          >
            <FaLock size={11} /> Private Repos Only
          </span>
        </div>

        <div
          style={{
            fontSize: "12px",
            color: "#b8c6d1",
            background: "rgba(255,255,255,0.05)",
            padding: "8px 10px",
            borderRadius: "6px",
            marginBottom: "14px",
          }}
        >
          Plugin settings often contain API keys or user tokens. Decky Sync enforces{" "}
          <code>private: true</code> on the target GitHub repository and never pushes its
          own auth file.
        </div>

        {error && (
          <div
            style={{
              background: "rgba(239, 68, 68, 0.16)",
              border: "1px solid rgba(239, 68, 68, 0.45)",
              color: "#fecaca",
              padding: "8px 10px",
              borderRadius: "6px",
              fontSize: "12px",
              marginBottom: "12px",
            }}
          >
            {error}
          </div>
        )}

        {notice && (
          <div
            style={{
              background: "rgba(34, 197, 94, 0.15)",
              border: "1px solid rgba(34, 197, 94, 0.4)",
              color: "#bbf7d0",
              padding: "8px 10px",
              borderRadius: "6px",
              fontSize: "12px",
              marginBottom: "12px",
              display: "flex",
              alignItems: "center",
              gap: "8px",
            }}
          >
            <FaCheckCircle size={13} /> {notice}
          </div>
        )}

        {!status.authenticated ? (
          <>
            <Focusable
              flow-children="row"
              style={{ display: "flex", gap: "8px", marginBottom: "14px" }}
            >
              <DialogButton
                onClick={() => setAuthTab("qr")}
                style={{
                  flex: 1,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: "6px",
                  opacity: authTab === "qr" ? 1 : 0.65,
                }}
              >
                <FaQrcode size={13} /> QR Code Login
              </DialogButton>
              <DialogButton
                onClick={() => setAuthTab("pat")}
                style={{
                  flex: 1,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: "6px",
                  opacity: authTab === "pat" ? 1 : 0.65,
                }}
              >
                <FaKey size={13} /> Access Token (PAT)
              </DialogButton>
            </Focusable>

            {authTab === "qr" ? (
              <div>
                {!status.has_default_client_id && (
                  <div style={{ marginBottom: "10px" }}>
                    <TextField
                      label="GitHub OAuth App Client ID (Device Flow enabled)"
                      value={clientId}
                      placeholder="Ov23li..."
                      onChange={(e) => setClientId(e.target.value)}
                    />
                  </div>
                )}

                {!polling && !userCode ? (
                  <DialogButton
                    onClick={handleStartDeviceFlow}
                    disabled={busy}
                    style={{ width: "100%" }}
                  >
                    {busy ? "Requesting code..." : "Generate GitHub Login QR Code"}
                  </DialogButton>
                ) : (
                  <div
                    style={{
                      display: "flex",
                      gap: "16px",
                      alignItems: "center",
                      background: "rgba(255,255,255,0.04)",
                      padding: "12px",
                      borderRadius: "8px",
                    }}
                  >
                    <div
                      style={{
                        background: "#ffffff",
                        padding: "10px",
                        borderRadius: "8px",
                        flexShrink: 0,
                      }}
                    >
                      <QRCodeSVG value={qrValue} size={132} />
                    </div>
                    <div style={{ flex: 1 }}>
                      <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "4px" }}>
                        Scan with your phone or visit:
                      </div>
                      <div style={{ fontSize: "13px", fontWeight: 600, marginBottom: "10px" }}>
                        {verificationUri}
                      </div>
                      <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "4px" }}>
                        Enter 8-character code:
                      </div>
                      <div
                        style={{
                          fontSize: "24px",
                          fontWeight: 800,
                          letterSpacing: "3px",
                          color: "#66c0f4",
                          marginBottom: "10px",
                        }}
                      >
                        {userCode}
                      </div>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: "8px",
                          fontSize: "12px",
                          color: "#9ca3af",
                        }}
                      >
                        <Spinner /> Waiting for GitHub approval...
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div>
                <TextField
                  label="GitHub Personal Access Token (repo / private read-write scope)"
                  bIsPassword
                  value={patToken}
                  placeholder="ghp_... or github_pat_..."
                  onChange={(e) => setPatToken(e.target.value)}
                />
                <div style={{ marginTop: "10px" }}>
                  <DialogButton
                    onClick={handleSavePat}
                    disabled={busy || !patToken.trim()}
                    style={{ width: "100%" }}
                  >
                    {busy ? "Verifying token..." : "Verify & Sign In"}
                  </DialogButton>
                </div>
              </div>
            )}
          </>
        ) : (
          <div>
            <div
              style={{
                fontSize: "13px",
                marginBottom: "12px",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}
            >
              <span>
                Signed in as <strong>{status.username}</strong>
              </span>
              {status.repo_configured && (
                <span style={{ color: "#4ade80", fontSize: "12px" }}>
                  Vault: {status.repo_owner}/{status.repo_name}
                </span>
              )}
            </div>

            <div style={{ marginBottom: "14px" }}>
              <TextField
                label="Create or Link Private Vault Repository"
                value={newRepoName}
                placeholder="decky-sync-vault"
                onChange={(e) => setNewRepoName(e.target.value)}
              />
              <div style={{ marginTop: "8px" }}>
                <DialogButton
                  onClick={handleCreateOrLinkDefault}
                  disabled={busy}
                  style={{ width: "100%" }}
                >
                  {busy
                    ? "Setting up repository..."
                    : `Create / Link Private "${newRepoName.trim() || "decky-sync-vault"}"`}
                </DialogButton>
              </div>
            </div>

            {privateRepos.length > 0 && (
              <div
                style={{
                  borderTop: "1px solid rgba(255,255,255,0.1)",
                  paddingTop: "12px",
                  marginBottom: "12px",
                }}
              >
                <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "6px" }}>
                  Or pick an existing private repository:
                </div>
                <Focusable
                  flow-children="row"
                  style={{ display: "flex", gap: "8px", alignItems: "center" }}
                >
                  <div style={{ flex: 1 }}>
                    <Dropdown
                      rgOptions={privateRepos.map((r) => ({
                        data: r.full_name,
                        label: r.full_name,
                      }))}
                      selectedOption={selectedRepoFullName}
                      onChange={(opt) => {
                        if (opt?.data) {
                          setSelectedRepoFullName(String(opt.data));
                        }
                      }}
                    />
                  </div>
                  <DialogButton
                    onClick={handleLinkExistingRepo}
                    disabled={busy || !selectedRepoFullName}
                    style={{ width: "auto", minWidth: "100px" }}
                  >
                    Link
                  </DialogButton>
                </Focusable>
              </div>
            )}

            <DialogButton onClick={closeModal} style={{ width: "100%", marginTop: "8px" }}>
              Done
            </DialogButton>
          </div>
        )}
      </div>
    </ModalRoot>
  );
};
