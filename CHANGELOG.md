# Changelog

All notable changes to Decky Sync are documented in this file.

## v1.8.0

- Keep the previous Undo when a later import fails and its changes are reversed. Undo now names an import only if it would restore that import's files, and is no longer offered after it has been used.
- Compare settings with the folder an import would write to, including settings left behind by a plugin that is no longer installed. Review now says whether settings are replaced or merged, and how many local files are overwritten or removed.
- Save the plugin selection without uploading. Manual backups with no plugins selected are refused, and automatic backups follow the saved selection instead of reporting newly excluded plugins as missing.
- Show running and failed imports in Quick Access and on every tab, so leaving the wizard no longer hides the result. Failures say what happened to local files, and recovery instructions stay until dismissed.
- Rework GitHub sign-in. It explains which token to create, lets you cancel or replace a device code, shows when repositories are loading or could not be loaded, and ends on a clear **Connected** screen. Changing the vault is a separate step that says what happens to existing backups and automatic backups.
- Show running backups and imports in the **History** and **Settings** headings, and keep the focused row in place while they run.
- Return to the same row after going back from Review or a History version, and keep the History page that was open. **Refresh** now also works in History, and a failed refresh keeps the versions on screen usable.
- Give dialogs the same names and style as the rows that open them. Changing the backup folder is now separate from renaming the device and shows the resulting folder first.
- Count downgrades separately in the import summary, warn in Review about selected hardware-sensitive plugins, mark a selected **Remove** in amber, and list removals in the completion message.
- Wrap long device and vault names instead of running over other content, and use correct plurals in messages.
- Fix the **Install** and **Settings** toggles overlapping in the import and restore wizard.

## v1.7.1

- Warn that settings can contain secrets and are uploaded unencrypted. The warning appears when choosing plugins and before the first backup to a device folder.
- Keep a copy of a damaged Decky Sync settings file and explain the reset, instead of silently starting over. Automatic backups pause until a manual backup finishes, so plugins that were excluded are not uploaded by mistake.
- Stop saving settings when the existing file cannot be read or preserved, and show the error during vault setup.
- Keep messages about backups that need review visible while on battery power.
- Open the token file picker in the current user’s Downloads folder instead of `/home/deck/Downloads`.

## v1.7.0

- Add a full-screen Decky Sync interface with **Home**, **History** and **Settings** tabs (switch tabs with L1/R1). **Home** shows backup health, missing-plugin review prompts and other devices in the vault; **History** lists earlier backups alongside offline Undo; **Settings** groups plugin selection, automatic backups, GitHub vault setup and device identity.
- Slim down the Quick Access panel to backup status, **Open Decky Sync**, **Back Up Now** and Undo, staying in sync with the full-screen interface.
- Redesign the import and restore wizard into a compact, controller-friendly two-step flow that lists changed plugins first, marks downgrades clearly, collapses matching plugins, and highlights risky items in the review step.
- Separate the last automatic check time from the last uploaded backup so unchanged devices show as up to date, and list missing plugin names directly in the Home review banner when an automatic backup pauses for confirmation.

## v1.6.0

- Opt each device into automatic backups on a schedule, when Quick Access closes, or both. Checks run on external power by default, skip unchanged content, retry with backoff and notify once per failure streak. Automatic backups never overwrite a device folder changed elsewhere or confirm a removed plugin. Run a manual backup for those cases.
- Browse this device’s backup history and selectively restore plugins and settings from a specific version with offline Undo.
- Flag Battery Tracker as hardware-sensitive, including in older backups.
- Remove the **Use Testing Store Catalog** option. Plugins are matched against the stable Decky Store catalog. Plugins that don’t match it are backed up as plugin ZIPs.

## v1.5.0

- Transfer Heroic matches, sync preferences, collections, Favorites and Hidden games between devices. Choose which categories to import. Hidden games are unchecked by default, and device-specific settings stay local.
- Retry backups up to twice when another device updates the vault during upload. This fixes the “Update is not a fast forward” error without overwriting the other device's changes.
- Prevent simultaneous backups on the same device. If two devices use the same folder ID and their backups conflict, keep the existing backup and explain how to resolve the conflict.

## v1.5.0-alpha.1

- Optionally back up Heroic matches, sync preferences, collections, Favorites and Hidden games. Import categories independently and keep device-specific Heroic settings local.

## v1.4.0

- **Import and Undo now need Decky Loader v3.1.10 or later.** Earlier releases give the Deck user ownership of the plugins folder, so Decky Sync cannot protect its import files there. Backup still works on older releases.
- Keep import staging and the Undo archive in a root-only folder. **Undo for an import made with an earlier version is no longer available.** The old archive in the plugin runtime folder is left in place but never restored, because other processes could have changed it. The next import creates a new protected Undo snapshot.
- Undo restores the current files if a step fails, including saving the receipt. If recovery also fails, Undo keeps the recovery files and shows their location.
- Undo snapshots now keep symbolic links and save hard links as regular files, so plugins with a bundled virtual environment can be updated or removed through import. Import and Undo reject a symbolic link in place of a plugin's top-level `plugin.json`.
- Plugin ZIPs that store the same file twice now import with the last copy.
- New installations add a random suffix to the default device ID so devices with the same name can back up separately. Existing IDs stay unchanged. The import picker shows folder IDs when device names match.

## v1.3.3

- Tested in desktop mode with Decky Loader v4.0.0 and the latest (React 19) Steam client. Decky Loader v3 compatibility is kept.
- Mask the GitHub token field, which current Steam clients displayed in plain text.
- Keep loading spinners at a fixed size instead of filling the panel.
- Open the import wizard before closing the Quick Access menu, as Decky recommends for desktop Big Picture.
- Update `@decky/ui` to v5. `@decky/api` stays on 1.1.x because 1.2 targets a Decky v4-only API this plugin does not use.

## v1.3.1

- Safeguard existing backups when a device scan is empty or GitHub returns an incomplete file list.
- Skip symbolic links and keep Decky Sync credentials out of plugin backups.
- Speed up import previews by using saved settings hashes. Download and verify selected settings before changing local files.
- Recheck vault privacy before import and block plugins that request root access without disclosing it in the preview.
- Improve progress reporting and preserve the previous rollback archive when an import has no changes.

Store downloads now require HTTPS and a SHA-256 checksum. If an older backup lacks these, back up the source device again.

## v1.3.0

### Changed
- **Simplified to Per-Device Backup & Import/Export**: Removed the Shared Master (`master/`) baseline, revision tracking, behind/ahead conflict guards, publish log, and device-specific plugin pins.
- **Per-Device Folders Only**: Each device now simply backs up its current plugins and settings to its own `devices/<device-id>/` folder and selectively imports from other devices' folders via the Diff & Import Wizard.
- **Refreshed Quick Access & Import Wizard UI**: Streamlined Quick Access into *Device & Vault*, *Backup This Device*, *Import From Another Device*, and *Safety & Options*, with clearer backup/import wording throughout.
- **Legacy Vault Compatibility**: Existing vaults that still contain a `master/` folder are safely ignored on read and left untouched on write.

## v1.2.1
- Hardened GitHub setup and made pull operations safely recoverable with automatic rollback on failure.

## v1.2.0
- Added Shared Master baseline, publish log, pull-before-push guard, and device-specific plugin pins.

## v1.1.1
- Used certifi/system CA bundle `SSLContext` for SteamOS HTTPS requests.

## v1.1.0
- Added phone QR onboarding, token file import, and automatic private vault setup.

## v1.0.0
- Initial release of Decky Sync.
