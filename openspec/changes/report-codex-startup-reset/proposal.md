# Report an immediate Codex quota reset after response creation

## Why

Codex discards the reset from an insufficient_quota SSE event. Its app-server reads usage windows from the HTTP response headers.

## What Changes

Read ahead at most one event after creation within a short deadline. Transfer unfinished reads to the existing streaming cleanup owner. Do not infer a deadline for missing or stale evidence.

## Capabilities

### Modified Capabilities

- `responses-api-compat` governs this change.

## Impact

No schema or configuration changes.
