# Changelog

All notable changes to Decky Sync are documented in this file.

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
