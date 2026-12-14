# Decky Sync

[![Latest Release](https://img.shields.io/github/v/release/MatthewJohnstonDev/decky-setup-sync)](https://github.com/MatthewJohnstonDev/decky-setup-sync/releases/latest)
[![CI and Release](https://github.com/MatthewJohnstonDev/decky-setup-sync/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/MatthewJohnstonDev/decky-setup-sync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A **Decky Loader (v3+)** plugin for SteamOS devices that snapshots your installed plugins and configurations into per-device folders inside a **private GitHub repository**, and lets you selectively pull setups across devices through an interactive, controller-friendly **Diff & Import Wizard**.

> [!NOTE]
> **Early development:** This plugin started out as a personal project for my own setup, so expect some rough edges and a bit of jank in places. It has not yet been tested across a wide variety of SteamOS devices, screen resolutions, or Linux gaming distros (such as Bazzite). If you hit layout quirks or bugs on your setup, feel free to open an [issue](https://github.com/MatthewJohnstonDev/decky-setup-sync/issues).

## Features

- **Per-Device Isolation (`devices/<device-id>/`)**: Each device writes only to its own subfolder inside your private GitHub vault (`decky-sync-vault`), avoiding background sync conflicts.
- **Smart Hybrid Packaging**:
  - **Store Plugins**: Matched against the official Decky Store API (`plugins.deckbrew.xyz` / `testing.deckbrew.xyz`) and stored as lightweight `meta.json` references with version, download URL, and SHA-256 hash.
  - **Sideloaded / Custom Plugins**: Automatically re-packed from `$DECKY_HOME/plugins/<plugin>/` into a `plugin.zip` archive in the device's vault folder.
- **Zero External CLI Dependencies**: Built purely on Python 3.11+'s standard library HTTPS stack and GitHub's REST + Git Data Trees API—no `git` binary required on SteamOS's immutable root filesystem.
- **GitHub Sign-in**: Use OAuth Device Flow with a Device Flow-enabled GitHub OAuth App, or paste or import a personal access token directly on the Deck.
- **Full-Screen Controller-Friendly Pull Wizard**: Compares a remote device snapshot against your local device into 5 clear groups (*Missing Locally*, *Version Mismatch*, *Settings Differ*, *Local Only*, and *Identical*), with independent toggles for installing/matching versions and importing settings.
- **Hardware Mismatch Protection**: Known hardware/TDP plugins (PowerTools, SimpleDeckyTDP, Decky-Undervolt, etc.) are flagged `hardware_sensitive: true` and default to **unchecked** with a warning badge when pulling from a different hardware product (e.g., `Galileo` vs `Jupiter`).
- **Pre-Pull Rollback Snapshot**: Automatically creates `$DECKY_PLUGIN_RUNTIME_DIR/local-rollback.tar.gz` before modifying `$DECKY_HOME`, automatically restoring the original files if applying a pull fails and allowing offline one-click undo.

## Security Model & Why `"flags": ["root"]` Is Required

Many Decky plugins store API keys or tokens in plaintext inside `$DECKY_HOME/settings/` (e.g., SteamGridDB, RetroAchievements, HLTB). Decky Sync enforces two strict safeguards:

1. **Private Repositories Only**: `github_client.py` checks `repo["private"] is True` before linking a repository or pushing any data. Attempting to link or push to a public repository aborts with an error.
2. **Self-Exclusion & Isolated Auth Storage**: `scanner.py` always skips `decky-sync` itself, and authentication credentials live exclusively in `$DECKY_PLUGIN_SETTINGS_DIR/decky-sync-auth.json` (`0600` permissions on Linux/SteamOS), never included in GitHub snapshots.

**`flags: ["root"]` Justification (for Store Review):**
- Reading and restoring settings/plugin directories owned by both `root` and the Deck user inside `$DECKY_HOME/plugins/` and `$DECKY_HOME/settings/`.
- Setting proper POSIX ownership (`root:root` for plugins declaring `"root"` in their `plugin.json`, and the Deck user's UID/GID for standard plugins) when extracting pulled plugins.
- Restarting `plugin_loader.service` cleanly after applying pulled plugins and settings.

## Setup

1. Open **Decky Sync** in Quick Access and select **Connect GitHub**.
2. **OAuth App:** Enter the client ID of a GitHub OAuth App with Device Flow enabled, generate a device code, and scan the QR code to enter it on GitHub. After signing in, create or link your private vault.
3. **Paste / File:** Paste a personal access token directly on the Deck, or import a token file such as `~/Downloads/decky-sync-token.txt`. Decky Sync creates or links your private vault.

## How It Works

Decky Sync is a per-device **backup and import/export tool** backed by a private GitHub repository:

- **Per-Device Folders (`devices/<device-id>/`)**: Each device backs up its installed plugins and settings into its own isolated folder—no shared master folder or sync conflicts.
- **Backup This Device**: Upload your current plugins and settings (with optional plugin exclusions) into `devices/<this-device>/`.
- **Import From Another Device**: Pick any other device folder in your vault and use the full-screen Diff & Import Wizard to selectively install plugins and/or import settings.

The wizard uses saved file hashes for the preview and downloads selected settings when you apply the import. Older backups without hashes may need extra downloads during comparison. A checksum mismatch stops the import before any local files change.

Settings imports preserve local files that are absent from incomplete or legacy backups. Complete settings backups replace the local settings directory. Backups skip symbolic links.

Only use a vault whose writers you trust. Anyone who can read it can see backed-up settings, and imported plugins can run with root access. Store downloads require an HTTPS link and a SHA-256 checksum. If an older backup lacks these, make a fresh backup on the source device.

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

Contributions, bug reports, and feature requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
