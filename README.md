# Decky Sync

[![Latest Release](https://img.shields.io/github/v/release/MatthewJohnstonDev/decky-setup-sync)](https://github.com/MatthewJohnstonDev/decky-setup-sync/releases/latest)
[![CI and Release](https://github.com/MatthewJohnstonDev/decky-setup-sync/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/MatthewJohnstonDev/decky-setup-sync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A **Decky Loader (v3.1.10+)** plugin for SteamOS devices that snapshots your installed plugins and configurations into per-device folders inside a **private GitHub repository**, and lets you selectively pull setups across devices through an interactive, controller-friendly **import wizard**.

> [!NOTE]
> **Early development:** This plugin started out as a personal project for my own setup, so expect some rough edges and a bit of jank in places. It has not yet been tested across a wide variety of SteamOS devices, screen resolutions, or Linux gaming distros (such as Bazzite). If you hit layout quirks or bugs on your setup, feel free to open an [issue](https://github.com/MatthewJohnstonDev/decky-setup-sync/issues).

## Features

- **Per-Device Isolation (`devices/<device-id>/`)**: Each device writes only to its own subfolder inside your private GitHub vault (`decky-sync-vault`), avoiding background sync conflicts.
- **Automatic Backups**: Opt each device into scheduled uploads or checks when Quick Access closes, with power, change detection and notification preferences. Imports stay manual.
- **Smart Hybrid Packaging**:
  - **Store Plugins**: Matched against the stable Decky Store catalog (`plugins.deckbrew.xyz`) and stored as lightweight `meta.json` references with version, download URL, and SHA-256 hash.
  - **Sideloaded / Custom Plugins**: Automatically re-packed from `$DECKY_HOME/plugins/<plugin>/` into a `plugin.zip` archive in the device's vault folder.
- **Zero External CLI Dependencies**: Built purely on Python 3.11+'s standard library HTTPS stack and GitHub's REST + Git Data Trees API—no `git` binary required on SteamOS's immutable root filesystem.
- **GitHub Sign-in**: Use OAuth Device Flow with a Device Flow-enabled GitHub OAuth App, or paste or import a personal access token directly on the Deck.
- **Full-Screen Interface**: **Home** shows whether this device is backed up and which devices you can import from. **History** holds earlier backups and Undo. **Settings** covers plugin selection, automatic backups, the vault and the device's identity. Switch tabs with L1/R1. Quick Access keeps the backup status, **Back Up Now** and Undo.
- **Controller-Friendly Import Wizard**: Compares another device's backup with this one and lists plugins that are missing, have a different version or have different settings. Install plugins and import settings independently. Downgrades are marked. Plugins found only on this device stay unless you choose to remove them.
- **Hardware Mismatch Protection**: Hardware-sensitive plugins (Battery Tracker, PowerTools, SimpleDeckyTDP, Decky-Undervolt, etc.) are flagged `hardware_sensitive: true` and default to **unchecked** with a warning badge when pulling from a different hardware product (e.g., `Galileo` vs `Jupiter`).
- **Pre-Pull Rollback Snapshot**: Before applying an import, Decky Sync saves the affected files in `$DECKY_HOME/plugins/.decky-sync/local-rollback.tar.gz`. It restores them if the import fails and offers one-click offline Undo after success. A failed import that was fully reversed keeps the Undo from the import before it.

## Security Model & Why `"flags": ["root"]` Is Required

Many Decky plugins store API keys or tokens in plaintext inside `$DECKY_HOME/settings/` (e.g., SteamGridDB, RetroAchievements, HLTB). Decky Sync enforces two strict safeguards:

1. **Private Repositories Only**: `github_client.py` checks `repo["private"] is True` before linking a repository or pushing any data. Attempting to link or push to a public repository aborts with an error.
2. **Self-Exclusion & Isolated Auth Storage**: `scanner.py` always skips `decky-sync` itself, and authentication credentials live exclusively in `$DECKY_PLUGIN_SETTINGS_DIR/decky-sync-auth.json` (`0600` permissions on Linux/SteamOS), never included in GitHub snapshots.

**`flags: ["root"]` Justification (for Store Review):**
- Reading and restoring settings/plugin directories owned by both `root` and the Deck user inside `$DECKY_HOME/plugins/` and `$DECKY_HOME/settings/`.
- Keeping each plugin directory and its top-level `plugin.json` owned by `root:root` with mode `0755` on import and restore. Other files belong to root for plugins declaring `"root"` and to the Deck user otherwise.
- Protecting staged files and the Undo archive in a root-only directory (`0700`). Older archives in the user-writable runtime directory are left untouched and cannot be used for Undo. Each import creates a new protected snapshot, which is removed once Undo has used it.
- Import and Undo need Decky Loader v3.1.10 or later. Earlier releases give the Deck user ownership of `$DECKY_HOME/plugins/` at every start, so Decky Sync cannot protect its staging there and stops with "Unsafe Decky plugins directory permissions." Backup still works. Update Decky Loader to fix it.
- Restarting `plugin_loader.service` cleanly after applying pulled plugins and settings.

## Setup

1. Open **Decky Sync** in Quick Access, select **Set Up Decky Sync**, then **Connect GitHub**.
2. **Use a token:** On a phone or computer, open [github.com/settings/tokens](https://github.com/settings/tokens) and generate a classic token with the `repo` scope. Paste it on the Deck, or save it as `~/Downloads/decky-sync-token.txt` and choose **Find Token File**. Decky Sync creates your private vault, or uses the private repository that already has that name.
3. **Use a device code:** This needs your own GitHub OAuth App with Device Flow enabled. Enter its client ID, choose **Get Code**, and scan the QR code to enter the code on GitHub. Then choose or create your private vault.
4. The sign-in is finished when the screen says **Connected to** your vault.

## How It Works

Decky Sync is a per-device **backup and import/export tool** backed by a private GitHub repository:

- **Per-Device Folders (`devices/<device-id>/`)**: New installations save a random suffix with the device ID so two Decks with the same name can back up separately. Existing IDs stay unchanged. If two devices already share an ID, use **Settings → Device name and folder → Change Backup Folder** on one before backing up again.
- Select **Back Up Now** in Quick Access, or press **X** in the full-screen interface, to upload your plugins and settings to `devices/<this-device>/` using your saved exclusions.
- Open **History** to browse versions of the current device folder, newest first. Each entry shows the local time and a short version ID. Changing the backup folder changes which history you see. Press **Y** to refresh.
- **Import from another device**: Pick any other device on **Home** and use the import wizard to selectively install plugins and/or import settings.

Settings can contain secrets such as API keys. Backups are not encrypted, and earlier versions stay in the
vault's Git history. Decky Sync says so before the first backup to a device folder. To leave plugins out, use
**Settings → Plugins to back up**.

If Decky Sync's own settings file is damaged, it starts over and keeps the old file as
`decky-sync-config.damaged-<time>.json` in `~/homebrew/settings/decky-sync/`. Choose your vault again, then check
your plugin selection and Device Folder ID. Automatic backups wait until you finish a manual backup, because the
plugin exclusions were lost.

If another device finishes a backup while yours is uploading, Decky Sync retries up to twice
using the latest vault revision. If a different backup changed the same device folder, Decky Sync
keeps that backup and stops. Check **Settings → Device name and folder** on both devices
before retrying. Each device needs its own ID.

The wizard compares saved file hashes and shows counts of new, changed and local-only settings files.
It checks the folder the import would write to, even if the plugin is not installed. Review shows whether
settings are replaced or merged and how many local files are overwritten or removed.
It downloads selected settings when you apply the import. Battery Tracker stays visible but unchecked
on different hardware, including when you press **Y** (Recommended) with an older backup.
Older backups without hashes may need extra downloads during comparison. A checksum mismatch stops
the import before any local files change.

Settings imports preserve local files that are absent from incomplete or legacy backups. Complete settings backups replace the local settings directory. Vault backups skip symbolic links. Offline Undo preserves nested links in local plugin and settings folders, including absolute and dangling links, and saves hard links as regular files. Import and Undo reject a symbolic link in place of a plugin's top-level `plugin.json`. An import stops if it would write through a link while merging settings.

If Undo fails, Decky Sync tries to put the current files back. If that recovery also fails, the error shows the root-only folder holding the recovery files. Keep that folder until you have recovered your changes. The offline snapshot only contains files from before the import.

You can leave the wizard while an import runs. Quick Access and the full-screen interface show its progress, and keep a failure visible until you dismiss it.

Only use a vault whose writers you trust. Anyone who can read it can see backed-up settings, and imported plugins can run with root access. Store downloads require an HTTPS link and a SHA-256 checksum. If an older backup lacks these, make a fresh backup on the source device.

## Restore an earlier backup

1. Open **History** and choose a version. Use **Older** and **Newer** to browse more backups.
2. In the wizard, choose the plugins and settings to restore. **Uncheck All** lets you start with an empty selection.
3. Choose **Review Changes**, check the date and version ID, then select **Restore & Restart Decky**.
4. To reverse the last restore, choose **Undo Last Restore** in Quick Access or **History**. Undo works offline and covers local plugin and settings files. It cannot reverse Heroic choices already applied to Steam.

Restoring uses the reviewed version even if another backup arrives. It leaves the vault history intact.
Future automatic backups can save the restored files as a new version. Older Store plugins still need
their original verified downloads to be available.

## Automatic Backups

Open **Settings → Automatic backups** after linking a private vault. Automatic backups are off by default.
Enable them on this device and choose when to check.

| Trigger | Behavior |
| --- | --- |
| Schedule only (default) | Check every 6 hours, every 12 hours, daily (default) or weekly. A first or overdue check can run as soon as you save. |
| Quick Access close only | Check for changes three seconds after you close the Quick Access Menu from any tab. No periodic backups. |
| Both schedule and menu close | Use both triggers. An unchanged menu check leaves the scheduled deadline in place. |

Reopening the menu within three seconds cancels the pending check until the next close.
Switching tabs leaves the menu open. A menu check skips unchanged content, even if you allow
unchanged scheduled backups. Any successful upload restarts the schedule interval.

- By default, checks run on external power, including when the battery is full. Systems without a battery
  count as plugged in. Decky Sync checks for overdue work within a minute of waking while Decky is running.
  Quick Access can stay closed.
- Automatic backups use your saved exclusions. **New plugins and their settings are included unless excluded.**
  Settings can contain secrets. To change the selection, use **Settings → Plugins to back up** and choose **Save** before enabling automatic backups.
  A plugin you exclude later is removed from the latest backup by the next one. Earlier versions stay in **History**.
  Heroic matches and collections still require explicit opt-in and a fresh export from Heroic Integration.
- By default, unchanged files cause no commit. **Last backup** shows the last upload and **Checked** shows the last check. A scheduled check advances the timer
  even if nothing changed. You can enable success notifications. Failure notifications are on by default.
- If the network, store catalog or Heroic export is unavailable, Decky Sync retries after 5 minutes,
  doubling the delay up to an hour. It alerts you once per failure streak. Open Quick Access for the latest reason.
  If a previously backed-up plugin or all its settings disappear, Decky Sync names it on **Home**. Choose **Review Backup**
  to confirm the removal. Check unexpected folder conflicts before backing up manually.
- Signing out, changing vaults or changing the backup folder turns scheduling off. Enable it again for the new destination.

## Heroic Integration

Install [Decky Sync v1.5.0](https://github.com/MatthewJohnstonDev/decky-setup-sync/releases/tag/v1.5.0) on both devices. Decky Sync excludes itself from backups.
With [Heroic Integration Alpha 9](https://github.com/MatthewJohnstonDev/decky-heroic-integration/releases/tag/v0.1.0-alpha.9) or a compatible newer version loaded, open **Settings → Plugins to back up**, include Heroic Integration
and check **Include Heroic matches and collections**. This is opt-in. Quick backups remember your choice.
The export includes Favorites and Hidden games, which are visible to anyone who can read your private vault.
If an opted-in export fails, reload Heroic Integration or resolve duplicate shortcuts before retrying.
Unchecking the option on a new backup removes the portable files from the current snapshot.

Decky Sync stores two versioned files under the plugin's `portable/` folder, `matches.json` and
`collections.json`. It verifies both checksums for the preview. It skips Heroic's raw settings on backup and
import, including older vault snapshots containing SQLite databases and download state. Existing vault
history is unchanged. Make a fresh backup to enable the portable options.

On the other device, review the Heroic categories independently of plugin installation.
Source counts include existing choices. The recommended selection includes categories with additional data,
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
