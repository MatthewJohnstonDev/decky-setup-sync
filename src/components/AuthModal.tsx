import React, { useCallback, useEffect, useState } from "react";
import { openFilePicker, type FileSelectionType } from "@decky/api";
import {
  DialogButton,
  Dropdown,
  Focusable,
  ModalRoot,
  Spinner,
  TextField,
} from "@decky/ui";
import { QRCodeSVG } from "qrcode.react";
import {
  FaCheckCircle,
  FaFileImport,
  FaKey,
  FaLock,
  FaMobileAlt,
  FaQrcode,
  FaSync,
} from "react-icons/fa";
import {
  getPhoneSetupStatus,
  getStatus,
  importTokenFromFile,
  listPrivateRepos,
  pollDeviceAuth,
  quickConnectPat,
  setupRepository,
  startDeviceAuth,
  startPhoneSetup,
  stopPhoneSetup,
} from "../api";
import type { GitHubPrivateRepo, PhoneSetupStatus, PluginStatus } from "../types";

interface AuthModalProps {
  closeModal?: () => void;
  initialStatus: PluginStatus;
  onUpdated: (nextStatus: PluginStatus) => void;
}

type AuthTab = "phone" | "pat" | "oauth";

export const AuthModal: React.FC<AuthModalProps> = ({
  closeModal,
  initialStatus,
  onUpdated,
}) => {
  const [status, setStatus] = useState<PluginStatus>(initialStatus);
  const [authTab, setAuthTab] = useState<AuthTab>("phone");
  const [repoName, setRepoName] = useState<string>(
    initialStatus.repo_name || "decky-sync-vault"
  );

  // Phone QR local onboarding server state
  const [phoneSession, setPhoneSession] = useState<PhoneSetupStatus | null>(null);
  const [phoneStarting, setPhoneStarting] = useState<boolean>(false);

  // PAT / File state
  const [patToken, setPatToken] = useState<string>("");

  // Advanced OAuth App Device Flow state
  const [clientId, setClientId] = useState<string>(initialStatus.oauth_client_id || "");
  const [deviceCode, setDeviceCode] = useState<string>("");
  const [userCode, setUserCode] = useState<string>("");
  const [verificationUri, setVerificationUri] = useState<string>("");
  const [pollIntervalSec, setPollIntervalSec] = useState<number>(5);
  const [oauthPolling, setOauthPolling] = useState<boolean>(false);

  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");

  const [privateRepos, setPrivateRepos] = useState<GitHubPrivateRepo[]>([]);
  const [selectedRepoFullName, setSelectedRepoFullName] = useState<string>(
    initialStatus.repo_owner && initialStatus.repo_name
      ? `${initialStatus.repo_owner}/${initialStatus.repo_name}`
      : ""
  );

  const loadRepos = useCallback(async () => {
    const res = await listPrivateRepos();
    if (res.ok) {
      setPrivateRepos(res.repos);
      if (!selectedRepoFullName && res.repos.length > 0) {
        const match = res.repos.find((r) => r.name === "decky-sync-vault") || res.repos[0];
        setSelectedRepoFullName(match.full_name);
      }
    }
  }, [selectedRepoFullName]);

  useEffect(() => {
    if (status.authenticated) {
      loadRepos();
    }
  }, [status.authenticated, loadRepos]);

  const launchPhoneServer = useCallback(async () => {
    setError("");
    setPhoneStarting(true);
    try {
      const s = await startPhoneSetup(repoName);
      setPhoneSession(s);
    } catch (err) {
      setError(`Could not start local phone setup server: ${String(err)}`);
    } finally {
      setPhoneStarting(false);
    }
  }, [repoName]);

  // Automatically start the phone QR server when unauthenticated & on Phone QR tab
  useEffect(() => {
    if (!status.authenticated && authTab === "phone") {
      launchPhoneServer();
    }
    return () => {
      stopPhoneSetup().catch(() => {});
    };
  }, [status.authenticated, authTab]);

  // Poll Phone QR setup status while waiting
  useEffect(() => {
    if (
      status.authenticated ||
      authTab !== "phone" ||
      !phoneSession?.active ||
      phoneSession.status !== "waiting"
    ) {
      return;
    }
    let cancelled = false;
    const timer = setInterval(async () => {
      if (cancelled) return;
      try {
        const s = await getPhoneSetupStatus();
        if (cancelled) return;
        setPhoneSession(s);
        if (s.status === "completed") {
          clearInterval(timer);
          const next = await getStatus();
          if (cancelled) return;
          setStatus(next);
          onUpdated(next);
          setNotice(
            `Connected ${next.username} & linked private vault ${next.repo_owner}/${next.repo_name}`
          );
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 1200);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [status.authenticated, authTab, phoneSession?.active, phoneSession?.status, onUpdated]);

  // OAuth Device Flow polling (Advanced tab)
  useEffect(() => {
    if (!oauthPolling || !deviceCode) {
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      if (cancelled) return;
      const res = await pollDeviceAuth(clientId, deviceCode);
      if (cancelled) return;
      if (res.status === "authorized" && res.plugin_status) {
        setOauthPolling(false);
        setStatus(res.plugin_status);
        onUpdated(res.plugin_status);
        setNotice(`Signed in as ${res.username}. Pick or create a private vault below.`);
      } else if (res.status === "slow_down") {
        setPollIntervalSec((prev) => Math.max(prev + 2, res.interval || 10));
      } else if (res.status === "pending") {
        setPollIntervalSec(res.interval || 5);
      } else {
        setOauthPolling(false);
        setError(res.message || res.error || "GitHub login failed.");
      }
    }, pollIntervalSec * 1000);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [oauthPolling, deviceCode, pollIntervalSec, clientId, onUpdated]);

  const handleClose = () => {
    stopPhoneSetup().catch(() => {});
    closeModal?.();
  };

  const handleQuickConnectPat = async () => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const res = await quickConnectPat(patToken, repoName);
      if (!res.ok || !res.plugin_status) {
        setError(res.error || "Failed to connect with token.");
        return;
      }
      setStatus(res.plugin_status);
      onUpdated(res.plugin_status);
      setNotice(
        res.repo?.created
          ? `Connected ${res.username} & created private ${res.repo.owner}/${res.repo.name}!`
          : `Connected ${res.username} & linked private ${res.repo?.owner}/${res.repo?.name}!`
      );
    } finally {
      setBusy(false);
    }
  };

  const handleCheckDefaultTokenFile = async (explicitPath: string = "") => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const res = await importTokenFromFile(explicitPath, repoName);
      if (!res.ok || !res.plugin_status) {
        setError(res.error || "Failed to import token file.");
        return;
      }
      setStatus(res.plugin_status);
      onUpdated(res.plugin_status);
      setNotice(`Imported token & linked vault for ${res.username}!`);
    } finally {
      setBusy(false);
    }
  };

  const handleBrowseTokenFile = async () => {
    try {
      const res = await openFilePicker(
        0 as FileSelectionType,
        "/home/deck/Downloads",
        true,
        false
      );
      if (res?.realpath || res?.path) {
        await handleCheckDefaultTokenFile(res.realpath || res.path);
      }
    } catch {
      // User cancelled picker
    }
  };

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
      setOauthPolling(true);
    } finally {
      setBusy(false);
    }
  };

  const handleCreateOrLinkDefault = async () => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const target = repoName.trim() || "decky-sync-vault";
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
    if (!selectedRepoFullName.includes("/")) return;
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

  return (
    <ModalRoot onCancel={handleClose} closeModal={handleClose}>
      <div style={{ padding: "8px 4px", minWidth: "500px", maxWidth: "640px" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "10px",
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

        {error && (
          <div
            style={{
              background: "rgba(239, 68, 68, 0.16)",
              border: "1px solid rgba(239, 68, 68, 0.45)",
              color: "#fecaca",
              padding: "8px 10px",
              borderRadius: "6px",
              fontSize: "12px",
              marginBottom: "10px",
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
              marginBottom: "10px",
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
              style={{ display: "flex", gap: "8px", marginBottom: "12px" }}
            >
              <DialogButton
                onClick={() => setAuthTab("phone")}
                style={{
                  flex: 1.2,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: "6px",
                  opacity: authTab === "phone" ? 1 : 0.65,
                }}
              >
                <FaMobileAlt size={13} /> Phone QR (Easiest)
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
                <FaKey size={12} /> Paste / File
              </DialogButton>
              <DialogButton
                onClick={() => setAuthTab("oauth")}
                style={{
                  flex: 1,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: "6px",
                  opacity: authTab === "oauth" ? 1 : 0.65,
                }}
              >
                <FaQrcode size={12} /> OAuth App
              </DialogButton>
            </Focusable>

            {authTab === "phone" && (
              <div
                style={{
                  display: "flex",
                  gap: "16px",
                  alignItems: "center",
                  background: "rgba(255,255,255,0.04)",
                  border: "1px solid rgba(255,255,255,0.08)",
                  padding: "14px",
                  borderRadius: "8px",
                }}
              >
                <div
                  style={{
                    background: "#ffffff",
                    padding: "10px",
                    borderRadius: "8px",
                    flexShrink: 0,
                    minWidth: "152px",
                    minHeight: "152px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                  }}
                >
                  {phoneSession?.url ? (
                    <QRCodeSVG value={phoneSession.url} size={136} />
                  ) : (
                    <Spinner />
                  )}
                </div>

                <div style={{ flex: 1, fontSize: "12px", lineHeight: 1.5 }}>
                  <div style={{ fontSize: "15px", fontWeight: 700, marginBottom: "6px" }}>
                    No typing needed on Steam Deck
                  </div>
                  <div style={{ color: "#c6d4df" }}>
                    <strong>1.</strong> Scan this QR code on your phone (same Wi-Fi).
                    <br />
                    <strong>2.</strong> Tap the GitHub button on the phone page &amp; copy your token.
                    <br />
                    <strong>3.</strong> Paste &amp; tap <em>Connect</em> — this Deck automatically links a private <code>{repoName || "decky-sync-vault"}</code> repo!
                  </div>

                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      marginTop: "10px",
                      gap: "8px",
                    }}
                  >
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                        color: "#9ca3af",
                      }}
                    >
                      <Spinner />
                      {phoneStarting
                        ? "Starting..."
                        : phoneSession?.status === "expired"
                        ? "QR expired — refresh"
                        : `Waiting (${phoneSession?.lan_ip || "LAN"})`}
                    </span>
                    <DialogButton
                      onClick={launchPhoneServer}
                      disabled={phoneStarting}
                      style={{
                        width: "auto",
                        padding: "5px 10px",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      <FaSync size={11} /> New QR
                    </DialogButton>
                  </div>
                </div>
              </div>
            )}

            {authTab === "pat" && (
              <div>
                <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "8px" }}>
                  Paste a GitHub Personal Access Token (<code>repo</code> scope), or import it from a <code>.txt</code> file—your private vault is created automatically.
                </div>

                <TextField
                  label="GitHub Access Token"
                  bIsPassword
                  value={patToken}
                  placeholder="ghp_... or github_pat_..."
                  onChange={(e) => setPatToken(e.target.value)}
                />

                <div style={{ marginTop: "8px", marginBottom: "10px" }}>
                  <TextField
                    label="Private Vault Repository Name"
                    value={repoName}
                    placeholder="decky-sync-vault"
                    onChange={(e) => setRepoName(e.target.value)}
                  />
                </div>

                <DialogButton
                  onClick={handleQuickConnectPat}
                  disabled={busy || !patToken.trim()}
                  style={{ width: "100%", marginBottom: "8px" }}
                >
                  {busy ? "Connecting & Creating Vault..." : "Connect & Auto-Setup Private Vault"}
                </DialogButton>

                <Focusable flow-children="row" style={{ display: "flex", gap: "8px" }}>
                  <DialogButton
                    onClick={handleBrowseTokenFile}
                    disabled={busy}
                    style={{
                      flex: 1,
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      gap: "6px",
                    }}
                  >
                    <FaFileImport size={12} /> Pick Token File
                  </DialogButton>
                  <DialogButton
                    onClick={() => handleCheckDefaultTokenFile("")}
                    disabled={busy}
                    style={{ flex: 1 }}
                  >
                    Import Downloads/decky-sync-token.txt
                  </DialogButton>
                </Focusable>
              </div>
            )}

            {authTab === "oauth" && (
              <div>
                <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "8px" }}>
                  Advanced: Sign in via a custom GitHub OAuth App (Device Flow enabled). For zero-config setup, use <strong>Phone QR</strong> instead.
                </div>
                {!status.has_default_client_id && (
                  <div style={{ marginBottom: "10px" }}>
                    <TextField
                      label="GitHub OAuth App Client ID"
                      value={clientId}
                      placeholder="Ov23li..."
                      onChange={(e) => setClientId(e.target.value)}
                    />
                  </div>
                )}

                {!oauthPolling && !userCode ? (
                  <DialogButton
                    onClick={handleStartDeviceFlow}
                    disabled={busy}
                    style={{ width: "100%" }}
                  >
                    {busy ? "Requesting code..." : "Generate OAuth Device Code"}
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
                      <QRCodeSVG value={verificationUri} size={120} />
                    </div>
                    <div style={{ flex: 1 }}>
                      <div style={{ fontSize: "12px", color: "#b8c6d1" }}>{verificationUri}</div>
                      <div
                        style={{
                          fontSize: "22px",
                          fontWeight: 800,
                          letterSpacing: "3px",
                          color: "#66c0f4",
                          margin: "6px 0",
                        }}
                      >
                        {userCode}
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", color: "#9ca3af" }}>
                        <Spinner /> Waiting for approval...
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        ) : (
          <div>
            <div
              style={{
                fontSize: "13px",
                marginBottom: "12px",
                padding: "10px 12px",
                background: "rgba(74, 222, 128, 0.08)",
                border: "1px solid rgba(74, 222, 128, 0.3)",
                borderRadius: "8px",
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

            <div style={{ marginBottom: "12px" }}>
              <TextField
                label="Private Vault Repository Name"
                value={repoName}
                placeholder="decky-sync-vault"
                onChange={(e) => setRepoName(e.target.value)}
              />
              <div style={{ marginTop: "8px" }}>
                <DialogButton
                  onClick={handleCreateOrLinkDefault}
                  disabled={busy}
                  style={{ width: "100%" }}
                >
                  {busy
                    ? "Setting up repository..."
                    : status.repo_configured
                    ? `Switch / Create Private "${repoName.trim() || "decky-sync-vault"}"`
                    : `Create / Link Private "${repoName.trim() || "decky-sync-vault"}"`}
                </DialogButton>
              </div>
            </div>

            {privateRepos.length > 0 && (
              <div
                style={{
                  borderTop: "1px solid rgba(255,255,255,0.1)",
                  paddingTop: "10px",
                  marginBottom: "10px",
                }}
              >
                <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "6px" }}>
                  Or choose an existing private repository:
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

            <DialogButton onClick={handleClose} style={{ width: "100%", marginTop: "8px" }}>
              Done
            </DialogButton>
          </div>
        )}
      </div>
    </ModalRoot>
  );
};
