## Why

Codex continuity fails on root turn metadata. A confirmed subscription refusal can become an owner error, a generic selection failure or an unrecognizable stream disconnect. Clients then retry too often and lose the reset time.

## What Changes

Validate root turn IDs in native history. Share the pre-acceptance decision and carry scoped reset evidence through selection and terminal delivery.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers replay, rejection and reset semantics.

## Impact

Codex and public Responses HTTP, bridge and WebSocket paths. No configuration or schema changes.
