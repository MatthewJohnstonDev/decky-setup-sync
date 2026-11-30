# Decky Sync

A **Decky Loader (v3+)** plugin for SteamOS devices that snapshots your installed plugins and configurations into per-device folders inside a **private GitHub repository**, and lets you selectively pull setups across devices through an interactive, controller-friendly **Diff & Import Wizard**.

## Features

- **Per-Device Isolation (`devices/<device-id>/`)**: Each device writes only to its own subfolder inside your private GitHub vault (`decky-sync-vault`), avoiding background sync conflicts.
- **Smart Hybrid Packaging**:
  - **Store Plugins**: Matched against the official Decky Store API (`plugins.deckbrew.xyz` / `testing.deckbrew.xyz`) and stored as lightweight `meta.json` references with version, download URL, and SHA-256 hash.
  - **Sideloaded / Custom Plugins**: Automatically re-packed from `$DECKY_HOME/plugins/<plugin>/` into a `plugin.zip` archive in the device's vault folder.
- **Zero External CLI Dependencies**: Built purely on Python 3.11+'s standard library HTTPS stack and GitHub's REST + Git Data Trees API—no `git` binary required on SteamOS's immutable root filesystem.
- **QR Code Login + PAT Fallback**: Supports GitHub OAuth Device Flow (scan a QR code on your phone instead of typing long tokens on the Deck virtual keyboard) as well as Personal Access Tokens (`repo` scope).
- **Full-Screen Controller-Friendly Pull Wizard**: Compares a remote device snapshot against your local device into 5 clear groups (*Missing Locally*, *Version Mismatch*, *Settings Differ*, *Local Only*, and *Identical*), with independent toggles for installing/matching versions and importing settings.
- **Hardware Mismatch Protection**: Known hardware/TDP plugins (PowerTools, SimpleDeckyTDP, Decky-Undervolt, etc.) are flagged `hardware_sensitive: true` and default to **unchecked** with a warning badge when pulling from a different hardware product (e.g., `Galileo` vs `Jupiter`).
- **Pre-Pull Rollback Snapshot**: Automatically creates `$DECKY_PLUGIN_RUNTIME_DIR/local-rollback.tar.gz` before modifying `$DECKY_HOME`, allowing offline one-click restoration.

## Security Model & Why `"flags": ["root"]` Is Required

Many Decky plugins store API keys or tokens in plaintext inside `$DECKY_HOME/settings/` (e.g., SteamGridDB, RetroAchievements, HLTB). Decky Sync enforces two strict safeguards:

1. **Private Repositories Only**: `github_client.py` checks `repo["private"] is True` before linking a repository or pushing any data. Attempting to link or push to a public repository aborts with an error.
2. **Self-Exclusion & Isolated Auth Storage**: `scanner.py` always skips `decky-sync` itself, and authentication credentials live exclusively in `$DECKY_PLUGIN_SETTINGS_DIR/decky-sync-auth.json` (`0600` permissions on Linux/SteamOS), never included in GitHub snapshots.

**`flags: ["root"]` Justification (for Store Review):**
- Reading and restoring settings/plugin directories owned by both `root` and the Deck user inside `$DECKY_HOME/plugins/` and `$DECKY_HOME/settings/`.
- Setting proper POSIX ownership (`root:root` for plugins declaring `"root"` in their `plugin.json`, and the Deck user's UID/GID for standard plugins) when extracting pulled plugins.
- Restarting `plugin_loader.service` cleanly after applying pulled plugins and settings.

## GitHub OAuth Device Flow Setup

To enable one-tap QR code sign-in without entering a Client ID in the UI:
1. Create a **GitHub OAuth App** in GitHub Settings → Developer settings → OAuth Apps.
2. Enable **Device Flow** on the OAuth App (no Client Secret is required or shipped in the plugin).
3. Either enter the Client ID directly in the Decky Sync **Connect GitHub Vault** modal, or set `DEFAULT_GITHUB_CLIENT_ID` in `py_modules/config.py` before building.
4. Alternatively, use the **Personal Access Token** tab in the modal with a fine-grained or classic token that has **private repo (`repo`)** access.

## Repository Vault Structure

```text
decky-sync-vault/
├── vault.json
└── devices/
    ├── steam-deck-oled/
    │   ├── device.json
    │   └── plugins/
    │       ├── SDH-CssLoader/
    │       │   ├── meta.json
    │       │   └── settings/
    │       └── Custom-Sideload-Plugin/
    │           ├── meta.json
    │           ├── plugin.zip
    │           └── settings/
    └── living-room-steamos/
        └── ...
```

## Development, Testing & Packaging

```bash
# Install frontend dependencies
npm install --legacy-peer-deps

# Typecheck & run frontend unit tests
npm run typecheck
npm run test:frontend

# Run Python backend & desktop mock harness tests (two simulated Steam Decks + mock GitHub server)
python -m unittest discover -s tests -v

# Build Rollup bundle & package deployable ZIP (build/decky-sync.zip)
npm run build
npm run package
```

Deploy `build/decky-sync.zip` on your Steam Deck via **Decky Settings → Developer → Install Plugin from ZIP File**.
