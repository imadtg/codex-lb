## Why

A failed attempt can leave additional user messages and developer updates in the next full resend. Checking only the last user message makes an otherwise portable turn depend on its old account after a reset.

## What Changes

Preserve consecutive unanswered inputs under the existing native verification rules. Exercise the sequence as a variable in the offline checker.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers successive unanswered follow-ups after an exact native prefix.

## Impact

Shared Codex replay validation and offline coverage. No settings, schema or client changes.
