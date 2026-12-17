# Preserve known model omissions during incomplete discovery

## Why

A failed refresh for one account can previously have sent a request to a different account known to lack the requested model.

## What Changes

Use positive account evidence to distinguish a genuine omission from bootstrap metadata. Consult the same evidence on bridge reuse. Keep the registry globally non-authoritative until complete.

## Capabilities

### Modified Capabilities

- `model-catalog-compat` governs this change.

## Impact

No schema or configuration changes.
