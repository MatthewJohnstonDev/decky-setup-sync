import React, { useCallback, useEffect, useState } from "react";
import { openFilePicker, type FileSelectionType } from "@decky/api";
import {
  DialogButton,
  Dropdown,
  Focusable,
  ModalRoot,
  TextField,
} from "@decky/ui";
import { QRCodeSVG } from "qrcode.react";
import {
  FaCheckCircle,
  FaFileImport,
  FaKey,
  FaLock,
  FaQrcode,
} from "react-icons/fa";
import {
  importTokenFromFile,
  listPrivateRepos,
  pollDeviceAuth,
  quickConnectPat,
  setupRepository,
  startDeviceAuth,
} from "../api";
import type { GitHubPrivateRepo, PluginStatus } from "../types";
import { InlineSpinner } from "./InlineSpinner";

interface AuthModalProps {
  closeModal?: () => void;
  initialStatus: PluginStatus;
  onUpdated: (nextStatus: PluginStatus) => void;
}

type AuthTab = "pat" | "oauth";

// Current Steam clients ignore bIsPassword and only honor the native input type,
// which @decky/ui does not declare on TextFieldProps.
const PASSWORD_INPUT_PROPS = { type: "password" };

export const AuthModal: React.FC<AuthModalProps> = ({
  closeModal,
  initialStatus,
  onUpdated,
}) => {
  const [status, setStatus] = useState<PluginStatus>(initialStatus);
  const [authTab, setAuthTab] = useState<AuthTab>(
    initialStatus.has_default_client_id || initialStatus.oauth_client_id ? "oauth" : "pat"
  );
  const [repoName, setRepoName] = useState<string>(
    initialStatus.repo_name || "decky-sync-vault"
  );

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
      setSelectedRepoFullName((current) =>
        res.repos.some((r) => r.full_name === current)
          ? current
          : res.repos.find((r) => r.name === "decky-sync-vault")?.full_name ?? res.repos[0]?.full_name ?? ""
      );
    } else {
      setError(res.error || "Could not list private repositories.");
    }
  }, []);

  useEffect(() => {
    if (status.authenticated) {
      loadRepos();
    }
  }, [status.authenticated, status.username, loadRepos]);

  useEffect(() => {
    if (!oauthPolling || !deviceCode) {
      return;
    }
    let cancelled = false;
    let intervalSec = pollIntervalSec;
    let timer: ReturnType<typeof setTimeout>;

    const fail = (message: string) => {
      setOauthPolling(false);
      setUserCode("");
      setDeviceCode("");
      setError(message);
    };

    const poll = async () => {
      try {
        const res = await pollDeviceAuth(clientId, deviceCode);
        if (cancelled) return;
        if (res.status === "authorized" && res.plugin_status) {
          setOauthPolling(false);
          setStatus(res.plugin_status);
          onUpdated(res.plugin_status);
          setNotice(`Signed in as ${res.username}. Pick or create a private vault below.`);
        } else if (res.status === "slow_down" || res.status === "pending") {
          intervalSec = res.status === "slow_down"
            ? Math.max(intervalSec + 5, res.interval || 0)
            : Math.max(intervalSec, res.interval || 0);
          timer = setTimeout(poll, intervalSec * 1000);
        } else {
          fail(res.message || res.error || "GitHub login failed.");
        }
      } catch {
        if (!cancelled) fail("Could not check GitHub authorization. Generate a new code to try again.");
      }
    };
    timer = setTimeout(poll, intervalSec * 1000);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [oauthPolling, deviceCode, pollIntervalSec, clientId, onUpdated]);

  const handleClose = () => {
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
      setPatToken("");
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
        initialStatus.downloads_dir,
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

            {authTab === "pat" && (
              <div>
                <div style={{ fontSize: "12px", color: "#b8c6d1", marginBottom: "8px" }}>
                  Paste a GitHub Personal Access Token (<code>repo</code> scope), or import it from a <code>.txt</code> file—your private vault is created automatically.
                </div>

                <TextField
                  label="GitHub Access Token"
                  bIsPassword
                  {...PASSWORD_INPUT_PROPS}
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
                  Scan the QR code and enter the displayed code on GitHub. This option requires an OAuth App with Device Flow enabled.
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
                        <InlineSpinner /> Waiting for approval...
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
