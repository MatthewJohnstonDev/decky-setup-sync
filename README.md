# Decky Sync

[![Latest Release](https://img.shields.io/github/v/release/MatthewJohnstonDev/decky-setup-sync)](https://github.com/MatthewJohnstonDev/decky-setup-sync/releases/latest)
[![CI and Release](https://github.com/MatthewJohnstonDev/decky-setup-sync/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/MatthewJohnstonDev/decky-setup-sync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A **Decky Loader (v3.1.10+)** plugin for SteamOS devices that snapshots your installed plugins and configurations into per-device folders inside a **private GitHub repository**, and lets you selectively pull setups across devices through an interactive, controller-friendly **Diff & Import Wizard**.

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
- **Pre-Pull Rollback Snapshot**: Before applying an import, Decky Sync saves the affected files in `$DECKY_HOME/plugins/.decky-sync/local-rollback.tar.gz`. It restores them if the import fails and offers one-click offline Undo after success.

## Security Model & Why `"flags": ["root"]` Is Required

Many Decky plugins store API keys or tokens in plaintext inside `$DECKY_HOME/settings/` (e.g., SteamGridDB, RetroAchievements, HLTB). Decky Sync enforces two strict safeguards:

1. **Private Repositories Only**: `github_client.py` checks `repo["private"] is True` before linking a repository or pushing any data. Attempting to link or push to a public repository aborts with an error.
2. **Self-Exclusion & Isolated Auth Storage**: `scanner.py` always skips `decky-sync` itself, and authentication credentials live exclusively in `$DECKY_PLUGIN_SETTINGS_DIR/decky-sync-auth.json` (`0600` permissions on Linux/SteamOS), never included in GitHub snapshots.

**`flags: ["root"]` Justification (for Store Review):**
- Reading and restoring settings/plugin directories owned by both `root` and the Deck user inside `$DECKY_HOME/plugins/` and `$DECKY_HOME/settings/`.
- Keeping each plugin directory and its top-level `plugin.json` owned by `root:root` with mode `0755` on import and restore. Other files belong to root for plugins declaring `"root"` and to the Deck user otherwise.
- Protecting staged files and the Undo archive in a root-only directory (`0700`). Older archives in the user-writable runtime directory are left untouched and cannot be used for Undo. A successful import creates a new protected snapshot.
- Import and Undo need Decky Loader v3.1.10 or later. Earlier releases give the Deck user ownership of `$DECKY_HOME/plugins/` at every start, so Decky Sync cannot protect its staging there and stops with "Unsafe Decky plugins directory permissions." Backup still works. Update Decky Loader to fix it.
- Restarting `plugin_loader.service` cleanly after applying pulled plugins and settings.

## Setup

1. Open **Decky Sync** in Quick Access and select **Connect GitHub**.
2. **OAuth App:** Enter the client ID of a GitHub OAuth App with Device Flow enabled, generate a device code, and scan the QR code to enter it on GitHub. After signing in, create or link your private vault.
3. **Paste / File:** Paste a personal access token directly on the Deck, or import a token file such as `~/Downloads/decky-sync-token.txt`. Decky Sync creates or links your private vault.

## How It Works

Decky Sync is a per-device **backup and import/export tool** backed by a private GitHub repository:

- **Per-Device Folders (`devices/<device-id>/`)**: New installations save a random suffix with the device ID so two Decks with the same name can back up separately. Existing IDs stay unchanged. If two devices already share an ID, use **Rename Device Identity** to change the **Device Folder ID** on one before backing up again.
- **Backup This Device**: Upload your current plugins and settings (with optional plugin exclusions) into `devices/<this-device>/`.
- **Import From Another Device**: Pick any other device folder in your vault and use the full-screen Diff & Import Wizard to selectively install plugins and/or import settings.

If another device finishes a backup while yours is uploading, Decky Sync retries up to twice
using the latest vault revision. If a different backup changed the same device folder, Decky Sync
keeps that backup and stops. Check **Rename Device Identity → Device Folder ID** on both devices
before retrying. Each device needs its own ID.

The wizard uses saved file hashes for the preview and downloads selected settings when you apply the import. Older backups without hashes may need extra downloads during comparison. A checksum mismatch stops the import before any local files change.

Settings imports preserve local files that are absent from incomplete or legacy backups. Complete settings backups replace the local settings directory. Vault backups skip symbolic links. Offline Undo preserves nested links in local plugin and settings folders, including absolute and dangling links, and saves hard links as regular files. Import and Undo reject a symbolic link in place of a plugin's top-level `plugin.json`. An import stops if it would write through a link while merging settings.

If Undo fails, Decky Sync tries to put the current files back. If that recovery also fails, the error shows the root-only folder holding the recovery files. Keep that folder until you have recovered your changes. The offline snapshot only contains files from before the import.

Only use a vault whose writers you trust. Anyone who can read it can see backed-up settings, and imported plugins can run with root access. Store downloads require an HTTPS link and a SHA-256 checksum. If an older backup lacks these, make a fresh backup on the source device.

## Heroic Integration

Install [Decky Sync v1.5.0](https://github.com/MatthewJohnstonDev/decky-setup-sync/releases/tag/v1.5.0) on both devices. Decky Sync excludes itself from backups.
With [Heroic Integration Alpha 9](https://github.com/MatthewJohnstonDev/decky-heroic-integration/releases/tag/v0.1.0-alpha.9) or a compatible newer version loaded, open **Choose Plugins to Backup…**, include Heroic Integration
and check **Include Heroic matches and collections**. This is opt-in. Quick backups remember your choice.
The export includes Favorites and Hidden games, which are visible to anyone who can read your private vault.
If an opted-in export fails, reload Heroic Integration or resolve duplicate shortcuts before retrying.
Unchecking the option on a new backup removes the portable files from the current snapshot.

Decky Sync stores two versioned files under the plugin's `portable/` folder, `matches.json` and
`collections.json`. It verifies both checksums for the preview. It skips Heroic's raw settings on backup and
import, including older vault snapshots containing SQLite databases and download state. Existing vault
history is unchanged. Make a fresh backup to enable the portable options.

On the other device, review the Heroic categories independently of plugin installation.
Source counts include existing choices. Recommended Defaults selects categories with additional data,
except Hidden. When the local library cannot be compared, all available categories except Hidden are
offered by default. A compatible Heroic Integration merges queued choices after restart.
Local manual decisions and explicit sync preferences take priority. Collection memberships wait
for local shortcuts without creating them. The offline snapshot covers the separate import queue
in `settings/.decky-sync-heroic/`. Undo cannot reverse decisions or Steam assignments already applied.

## Repository Vault Structure

```text
decky-sync-vault/
├── vault.json
└── devices/
    ├── steam-deck-oled-3b706cf1e8/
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
# Install dependencies
npm ci

# Typecheck, check Python, build, package, verify the ZIP and run all tests.
# CI runs the same command; a change is not done until it passes.
npm run check

# Install a test build on this Deck and restart Decky (asks for sudo).
# Undo with: npx decky-kit rollback
npm run deploy
```

Deploy `build/decky-sync.zip` on your Steam Deck via **Decky Settings → Developer → Install Plugin from ZIP File**.

Contributions, bug reports, and feature requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
