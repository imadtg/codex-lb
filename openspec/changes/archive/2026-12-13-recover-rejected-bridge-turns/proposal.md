## Why

A retiring bridge can send an empty success. A rejected proxy-generated reference can strand an otherwise recoverable full turn.

## What Changes

Adapt upstream #2818 for the downstream bridge. Retry a verified full resend on its account and replace a retiring connection before dispatch.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `responses-api-compat` covers replay and request ownership.

## Impact

Responses routing, bridge state and regression coverage. No schema changes.
