import React, { useCallback, useEffect, useRef, useState } from "react";
import { openFilePicker, type FileSelectionType } from "@decky/api";
import { DialogButton, Dropdown, Focusable, TextField } from "@decky/ui";
import { QRCodeSVG } from "qrcode.react";
import {
  importTokenFromFile,
  listPrivateRepos,
  pollDeviceAuth,
  quickConnectPat,
  setupRepository,
  startDeviceAuth,
} from "../api";
import type { GitHubPrivateRepo, PluginStatus } from "../types";
import { errorText } from "../utils/syncHelpers";
import { InlineSpinner } from "./InlineSpinner";
import { Modal } from "./Modal";

interface AuthModalProps {
  closeModal?: () => void;
  initialStatus: PluginStatus;
  onUpdated: (nextStatus: PluginStatus) => void;
}

interface DeviceLogin {
  deviceCode: string;
  userCode: string;
  uri: string;
  interval: number;
}

const DEFAULT_VAULT = "decky-sync-vault";

// Current Steam clients ignore bIsPassword and only honor the native input type,
// which @decky/ui does not declare on TextFieldProps.
const PASSWORD_INPUT_PROPS = { type: "password" };

export const AuthModal: React.FC<AuthModalProps> = ({ closeModal, initialStatus, onUpdated }) => {
  const [status, setStatus] = useState(initialStatus);
  const [method, setMethod] = useState<"token" | "device">(
    initialStatus.has_default_client_id || initialStatus.oauth_client_id ? "device" : "token"
  );
  const [changing, setChanging] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [token, setToken] = useState("");
  const [vaultName, setVaultName] = useState(DEFAULT_VAULT);
  const [clientId, setClientId] = useState(initialStatus.oauth_client_id || "");
  const [login, setLogin] = useState<DeviceLogin | null>(null);
  const [repos, setRepos] = useState<GitHubPrivateRepo[] | null>(null);
  const [reposError, setReposError] = useState("");
  const [selectedRepo, setSelectedRepo] = useState("");
  const loginId = useRef(0);

  const current = status.repo_configured ? `${status.repo_owner}/${status.repo_name}` : "";
  const choosing = status.authenticated && (!current || changing);
  const newName = vaultName.trim();

  const act = async (label: string, operation: () => Promise<void>) => {
    setBusy(label);
    setError("");
    try {
      await operation();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy("");
    }
  };
  const accept = (result: { ok: boolean; error?: string; plugin_status?: PluginStatus }) => {
    if (!result.ok || !result.plugin_status) throw Error(result.error || "GitHub did not accept the request.");
    setStatus(result.plugin_status);
    onUpdated(result.plugin_status);
    setChanging(false);
  };

  const loadRepos = useCallback(async () => {
    setRepos(null);
    setReposError("");
    try {
      const result = await listPrivateRepos();
      if (!result.ok) throw Error(result.error || "Could not list your private repositories.");
      setRepos(result.repos);
      const names = result.repos.map(repo => repo.full_name);
      setSelectedRepo(old => [old, names.find(name => name.endsWith("/" + DEFAULT_VAULT)), names[0]]
        .find(name => name && names.includes(name)) ?? "");
    } catch (err) {
      setReposError(errorText(err));
    }
  }, []);

  useEffect(() => {
    if (choosing) void loadRepos();
  }, [choosing, loadRepos]);

  useEffect(() => {
    if (!login) return;
    let cancelled = false;
    let interval = login.interval;
    let timer: number;
    const fail = (message: string) => {
      setLogin(null);
      setError(message);
    };
    const poll = async () => {
      try {
        const result = await pollDeviceAuth(clientId, login.deviceCode);
        // GitHub may approve just as the user cancels. The device is signed in either way, so say so.
        if (result.status === "authorized" && result.plugin_status) {
          setLogin(null);
          setStatus(result.plugin_status);
          onUpdated(result.plugin_status);
        } else if (cancelled) return;
        else if (result.status === "slow_down" || result.status === "pending") {
          interval = Math.max(interval + (result.status === "slow_down" ? 5 : 0), result.interval || 0);
          timer = window.setTimeout(poll, interval * 1000);
        } else fail(result.message || result.error || "GitHub sign-in failed.");
      } catch {
        if (!cancelled) fail("Could not check with GitHub. Get a new code to try again.");
      }
    };
    timer = window.setTimeout(poll, interval * 1000);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [login]);

  const connect = () => act("Connecting…", async () => {
    accept(await quickConnectPat(token, newName || DEFAULT_VAULT));
    setToken("");
  });
  const importToken = (path = "") => act("Reading token file…", async () =>
    accept(await importTokenFromFile(path, newName || DEFAULT_VAULT)));
  const browse = async () => {
    let path = "";
    try {
      const file = await openFilePicker(0 as FileSelectionType, initialStatus.downloads_dir, true, false);
      path = file?.realpath || file?.path;
    } catch {
      // The user closed the picker.
    }
    if (path) await importToken(path);
  };
  const getCode = () => {
    // The current code stays valid, and on screen, until a new one arrives.
    const id = ++loginId.current;
    return act("Getting a code…", async () => {
      const result = await startDeviceAuth(clientId.trim());
      if (id !== loginId.current) return;
      if (!result.ok || !result.device_code || !result.user_code) throw Error(result.error || "Could not get a code from GitHub.");
      setLogin({
        deviceCode: result.device_code,
        userCode: result.user_code,
        uri: result.verification_uri || "https://github.com/login/device",
        interval: result.interval || 5,
      });
    });
  };
  const choose = (next: typeof method) => {
    loginId.current++;
    setLogin(null);
    setError("");
    setMethod(next);
  };
  const link = () => act("Checking the repository…", async () => {
    const [owner, name] = selectedRepo.split("/", 2);
    accept(await setupRepository(name, owner, false));
  });
  const create = () => act("Setting up the vault…", async () => accept(await setupRepository(newName, "", true)));

  const message = busy ? <p role="status"><InlineSpinner /> {busy}</p>
    : error && <p className="is-error" role="alert">{error}</p>;

  if (status.authenticated && !choosing) return (
    <Modal title="GitHub vault" closeModal={closeModal}>
      <p className="is-ok">Connected to {current}</p>
      <p>Signed in as {status.username}. Backups from this device go to devices/{status.device_id} in this private repository.</p>
      <Focusable flow-children="row" className="dks-actions">
        <DialogButton className="is-primary is-wide" onClick={closeModal}>Done</DialogButton>
        <DialogButton onClick={() => { setError(""); setChanging(true); }}>Change Vault…</DialogButton>
      </Focusable>
    </Modal>
  );

  if (choosing) return (
    <Modal title={current ? "Change vault" : "Choose a vault"} closeModal={closeModal} help={current
      ? `Now using ${current}. Its backups stay there. Changing the vault turns off automatic backups until you enable them again.`
      : `Signed in as ${status.username}. Choose the private repository that will hold your backups.`}>
      <label>Use an existing private repository</label>
      {reposError ? <Focusable flow-children="row" className="dks-actions">
        <p className="is-error is-wide" role="alert">{reposError}</p>
        <DialogButton onClick={loadRepos}>Retry</DialogButton>
      </Focusable>
        : !repos ? <p><InlineSpinner /> Loading your repositories…</p>
        : !repos.length ? <p>No private repositories found. Create one below.</p>
        : <Focusable flow-children="row" className="dks-actions" style={{ marginTop: 0 }}>
          <div className="is-wide">
            <Dropdown rgOptions={repos.map(repo => ({ data: repo.full_name, label: repo.full_name }))}
              selectedOption={selectedRepo} onChange={(option) => setSelectedRepo(String(option.data))} />
          </div>
          <DialogButton onClick={link} disabled={!!busy || !selectedRepo || selectedRepo === current}>Use This</DialogButton>
        </Focusable>}
      <div className="dks-field" style={{ marginTop: "14px" }}>
        <TextField label="Or create a new one" value={vaultName} placeholder={DEFAULT_VAULT}
          description="Always private. If your account already has a private repository with this name, it is used."
          onChange={(e) => setVaultName(e.target.value)} />
      </div>
      {message}
      <Focusable flow-children="row" className="dks-actions">
        <DialogButton className="is-wide" onClick={create} disabled={!!busy || !newName}>Create Vault</DialogButton>
        <DialogButton onClick={current ? () => { setError(""); setChanging(false); } : closeModal}>
          {current ? "Back" : "Cancel"}
        </DialogButton>
      </Focusable>
    </Modal>
  );

  return (
    <Modal title="GitHub vault" closeModal={closeModal}
      help="Backups go to a private repository in your GitHub account. Public repositories are refused.">
      <Focusable flow-children="row" className="dks-actions" style={{ margin: "0 0 12px" }}>
        <DialogButton aria-pressed={method === "token"} disabled={!!busy} onClick={() => choose("token")}>Use a token</DialogButton>
        <DialogButton aria-pressed={method === "device"} disabled={!!busy} onClick={() => choose("device")}>Use a device code</DialogButton>
      </Focusable>

      {method === "token" ? <>
        <p>
          On a phone or computer, open github.com/settings/tokens and generate a classic token with
          the <strong>repo</strong> scope. Paste it here, or save it as decky-sync-token.txt in Downloads.
        </p>
        <div className="dks-field">
          <TextField label="GitHub token" bIsPassword {...PASSWORD_INPUT_PROPS} value={token} placeholder="ghp_…"
            onChange={(e) => setToken(e.target.value)} />
        </div>
        <div className="dks-field">
          <TextField label="Vault name" value={vaultName} placeholder={DEFAULT_VAULT}
            onChange={(e) => setVaultName(e.target.value)} />
        </div>
        {message}
        <Focusable flow-children="row" className="dks-actions">
          <DialogButton onClick={() => importToken()} disabled={!!busy}>Find Token File</DialogButton>
          <DialogButton onClick={browse} disabled={!!busy}>Browse…</DialogButton>
        </Focusable>
        <Focusable flow-children="row" className="dks-actions">
          <DialogButton className="is-primary is-wide" onClick={connect} disabled={!!busy || !token.trim()}>Connect</DialogButton>
          <DialogButton onClick={closeModal}>Cancel</DialogButton>
        </Focusable>
      </> : login ? <>
        <div className="dks-code">
          <QRCodeSVG value={login.uri} size={120} />
          <div>
            Scan, or open {login.uri.replace(/^https:\/\//, "")}, then enter:
            <strong>{login.userCode}</strong>
            <span role="status"><InlineSpinner /> Waiting for you to approve on GitHub…</span>
          </div>
        </div>
        {message}
        <Focusable flow-children="row" className="dks-actions">
          <DialogButton onClick={getCode} disabled={!!busy}>Get New Code</DialogButton>
          <DialogButton onClick={() => choose("device")}>Cancel</DialogButton>
        </Focusable>
      </> : <>
        <p>
          {status.has_default_client_id
            ? "Get a code, then approve it on your phone. Nothing to type on this device."
            : "For people with their own GitHub OAuth app that has Device Flow enabled. Otherwise, use a token."}
        </p>
        {!status.has_default_client_id && <div className="dks-field">
          <TextField label="OAuth app client ID" value={clientId} placeholder="Ov23li…"
            onChange={(e) => setClientId(e.target.value)} />
        </div>}
        {message}
        <Focusable flow-children="row" className="dks-actions">
          <DialogButton className="is-primary is-wide" onClick={getCode}
            disabled={!!busy || (!status.has_default_client_id && !clientId.trim())}>Get Code</DialogButton>
          <DialogButton onClick={closeModal}>Cancel</DialogButton>
        </Focusable>
      </>}
    </Modal>
  );
};
