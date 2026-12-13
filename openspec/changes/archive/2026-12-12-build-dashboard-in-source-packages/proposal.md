# Proposal

## Why

Installing from Git through uvx builds a wheel without running the release workflow. A clean checkout consequently serves the API with no dashboard.

## What Changes

- Make the Python build produce and verify the dashboard.
- Reuse those assets for wheels built from an sdist and keep editable installs lightweight.

## Capabilities

### Modified Capabilities

- `release-automation` covers dashboard availability across Python build paths.

## Impact

Source builds need Bun. Installing a wheel or building from the packaged sdist requires only the Python toolchain. Keep Nix's separate locked frontend derivation.
