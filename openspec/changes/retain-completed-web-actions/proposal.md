## Why

A complete native continuation with a multi-query or page action can fail with 502 when its owner runs out of quota. Current clients include those records in valid history.

## What Changes

- Keep completed, self-contained web actions through verified native replay.
- Reject incomplete and unknown fields. Keep all existing ownership and delivery gates.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers the native search history projection.

## Impact

Native Responses bridge replay, compatibility tests and operator guidance. No new settings or migrations.
