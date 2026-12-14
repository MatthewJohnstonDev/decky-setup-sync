# Contributing to Decky Sync

Thanks for your interest in contributing! Bug reports, feature ideas, and pull requests are all welcome.

## Reporting Bugs & Suggesting Features

- Check existing [Issues](https://github.com/MatthewJohnstonDev/decky-setup-sync/issues) first to avoid duplicates.
- Use the **Bug Report** or **Feature Request** template when opening a new issue.
- For bugs, include your plugin version, SteamOS/Decky Loader version, device, and steps to reproduce.

## Local Development

### Prerequisites

- Node.js 24+ (or 20+)
- Python 3.12+ (uses Python standard library only)
- `zip` CLI (for packaging)

### Setup & Validation

```bash
# Install frontend dependencies
npm ci --legacy-peer-deps

# Typecheck TypeScript
npm run typecheck

# Run frontend unit tests
npm run test:frontend

# Run Python backend unit tests
python3 -m unittest discover -s tests -v

# Build the plugin bundle
npm run build

# Package a release ZIP (build/decky-sync.zip)
npm run package
```

## Pull Requests

1. Fork the repository and create a branch from `main`.
2. Keep changes focused and add or update unit tests when changing behavior.
3. Make sure typechecking, frontend tests, Python tests, and the build all pass locally (CI will also run these checks automatically on your PR).
4. Open a Pull Request against `main` with a clear summary of your changes.

## Code of Conduct

Please note that this project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
