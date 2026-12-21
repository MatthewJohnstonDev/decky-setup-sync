# Agent instructions: Decky Sync

<!-- decky-kit:begin — managed by decky-plugin-kit. Edit templates/agents-shared.md in the kit, then run `npx decky-kit agents`. -->
## How to work on this plugin

Decky Sync is a [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin. It has a React frontend
(`src/` → `dist/index.js`, built with `@decky/rollup`) and a Python backend (`main.py` and `py_modules/`) that runs
inside Decky on a Steam Deck. Shared tooling comes from `decky-plugin-kit` (`npx decky-kit --help`).

### The loop for every change

1. **Read first.** Read the plugin-specific section below and the code you are about to change. Follow the existing
   patterns. If the request is ambiguous or needs a product decision, ask before building.
2. **Implement** the smallest change that does the job, with tests: frontend tests in `tests/*.test.mjs` or
   `tests/*.mjs`, backend tests in `tests/`. For a bug fix, add a test that fails without the fix where practical.
3. **Run `npm run check` and fix until it passes.** It typechecks, checks the Python, builds, packages
   `build/decky-sync.zip`, verifies the ZIP and runs every test. It stops at the first failing step. Fix the cause, then
   re-run the whole command. **The change is not done until `npm run check` passes.**
4. **Deploy to the Deck** with `npm run deploy` (see *Deploying* below). It installs a verified test build, restarts
   Decky and prints errors from the backend's new log. If it reports errors, fix them and go back to step 3.
5. **Hand over** with the report below. The user then tests by hand in Gaming Mode. When they report a problem, start
   again at step 1.

### Deploying

`~/homebrew/plugins` belongs to root, so deploy needs the user's sudo password.

- If you have a private secret prompt that saves the value to a file, ask for the sudo password that way and run
  `npm run deploy -- --sudo-password-file <file>`. Never ask for the password in chat, print it, or save it in the repo.
- Otherwise don't try to get around sudo. Run `npx decky-kit package --test --label <short-change-name>`, then ask the
  user to run `npm run deploy` themselves, or to install that ZIP from Decky → Settings → Developer → Install Plugin from
  ZIP File.
- If the user says the new build is broken, `npx decky-kit rollback` puts back the copy deploy replaced.

### Report at the end of every change

- **Changed:** what you changed and why, with the main files.
- **Check:** whether `npm run check` passed, or exactly which step fails and why you stopped.
- **Build:** whether it is deployed, or the path of the test ZIP.
- **Test on the Deck:** a short numbered checklist for *this* change. Say what to do in Gaming Mode, what "working"
  looks like, and which edge cases to try, including anything you could not check automatically.

### Guardrails

- **Don't weaken the checks to get a pass.** Don't delete, skip or loosen tests, and don't hide real type errors with
  `@ts-ignore` or `any`. Don't change `decky.strict`, `decky.policy` or the kit's `policy.json` unless asked. If a check
  looks wrong, stop and explain why.
- Don't edit or commit build output: `dist/`, `build/`, `test-builds/`.
- Change dependencies only with npm, never by editing `package-lock.json`, and say why you added one. Frontend
  dependencies are bundled into `dist/index.js`, so keep it small. React and `@decky/ui` come from Steam at runtime and
  must stay external.
- **Backend:** there is no pip on the Deck. Code may use only the standard library, `decky`, and modules shipped in
  `py_modules/`. It must parse as Python 3.11, and `main.py` must keep `class Plugin`. Log with `decky.logger`. Never log
  tokens, API keys or personal data.
- **User data:** settings live in `~/homebrew/settings/decky-sync/` and data in `~/homebrew/data/decky-sync/`. Never lose
  them. When a stored format changes, migrate the old one.
- Leave other plugins in `~/homebrew/plugins` alone. Restart Decky only through `npm run deploy` or `rollback`.
- **Git:** commit only when asked, following the style of `git log`. Never push, tag, release or bump the version
  unless asked.
- **Releases (only when asked):**
  1. Run `npm version <x.y.z> --no-git-tag-version` and update the CHANGELOG if there is one.
  2. Run `npm run check`.
  3. Commit as `vX.Y.Z: <summary>`.
  4. Create an annotated tag `vX.Y.Z` whose message is the user-facing release notes. CI publishes them as the GitHub
     release and rejects a tag that doesn't match `package.json`.

### Debugging

- Backend log: the newest file in `~/homebrew/logs/decky-sync/`.
- Frontend: turn on Decky → Settings → Developer → Allow Remote CEF Debugging, then open `chrome://inspect` against the
  Deck on port 8081.
- `npx decky-kit verify` explains packaging problems.
<!-- decky-kit:end -->

## This plugin

Decky Sync (slug `decky-sync`, repo `decky-setup-sync`) backs up each device's installed Decky plugins and settings to
a private GitHub vault (`devices/<device-id>/`) and imports them on other devices through the Diff & Import Wizard.
It runs with **`"flags": ["root"]`**.

**Security rules.** Read the README's *Security Model* before touching auth, the vault, scanning or installing.

- The backend runs as root. Every file write must stay in the expected Decky folders. Validate paths and names coming
  from the vault (no `..`, absolute paths or symlinks). Keep each plugin directory and its top-level `plugin.json`
  root-owned with mode `0755`. Other contents belong to root for `root`-flagged plugins and to the Deck user otherwise.
- Keep staging and Undo in `$DECKY_HOME/plugins/.decky-sync/` (root-only, `0700`). Never restore archives from the
  user-writable runtime folder. Only local Undo snapshots of plugins and settings may contain nested symlinks.
  Never follow them, and read live folders through `O_NOFOLLOW` descriptors.
- Push or link only to **private** repositories (`github_client.py` checks `repo["private"]`).
- Credentials live only in `$DECKY_PLUGIN_SETTINGS_DIR/decky-sync-auth.json` with mode `0600`. They never appear in
  snapshots, logs or frontend responses, and the token field stays masked in the UI.
- `scanner.py` always skips `decky-sync` itself.
- Keep the pre-pull rollback snapshot, and the checks for store downloads (HTTPS link plus SHA-256).
- Other plugins' settings can hold their secrets. Treat backed-up settings as sensitive.

Other notes:

- **Compatibility:** Decky Loader v3.1.10+. Import and Undo need the root-owned `plugins/` folder that release
  introduced, and refuse to run without it. `@decky/api` stays at 1.1.x on purpose (recorded in `package.json` →
  `decky.policy`).
- **Layout:**
  - `src/components/`: `QuickAccessPanel`, the full-screen `Dashboard` (`HomeTab`, `HistoryTab`, `SettingsTab`),
    `PullWizardPage` and the modals. `useSync.tsx` holds the status that Quick Access and the dashboard share, and runs
    backups and Undo. Full-screen styles are in `styles.tsx`.
  - `src/api.ts`.
  - `py_modules/`: `github_client.py` GitHub REST and Git Data API, `scanner.py`, `packager.py`, `differ.py`,
    `installer.py`, `config.py`.
  - The backend uses the standard library only, with no `git` binary.
- **Tests:** backend `tests/test_decky_sync.py`, using `tests/mock_harness.py` (two simulated Decks and a mock GitHub
  server). Add a case there for any backup or import behaviour you change. Frontend tests are in `tests/*.test.mjs`.
- **Releases:** add an entry to `CHANGELOG.md`.
- **Test on the Deck:** use a throwaway private vault. Back up, change a plugin or setting, then import, and check what
  the wizard groups show. Check that hardware-sensitive plugins default to unchecked, and that a failed import restores
  the rollback snapshot. Never point tests at the user's real vault without asking.
