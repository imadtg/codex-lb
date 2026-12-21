## Why

A refusal sent after HTTP commitment can lose its reset or its subscription classification. The installed Codex client also discards the reset when mapping a terminal quota error.

## What Changes

- Preserve subscription evidence at the streaming boundary and use the same classification as startup errors.
- Verify scoped reset recovery through a packaged server while retaining stock client controls.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers committed refusals before creation and after output.

## Impact

Subscription Responses streams and the optional stdio launcher. No schema or retry policy changes.
