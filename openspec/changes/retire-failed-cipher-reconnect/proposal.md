# Retire a closed bridge after failed ciphertext recovery

## Why

The reader of an old socket can wait forever after its reconnect failed and the session was detached.

## What Changes

Use existing retirement after drain. Leave a live connection or an in-progress handoff under the existing owner.

## Capabilities

### Modified Capabilities

- `responses-api-compat` governs this change.

## Impact

No schema or configuration changes.
