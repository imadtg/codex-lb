## Why

Raw HTTP can surface quota while other accounts remain available after a large history bypasses the bridge.

## What Changes

Extend only definitive early quota failures on verified unanchored histories. Keep the ordinary retry policy for other errors.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `responses-api-compat` covers replay and request ownership.

## Impact

Responses routing, bridge state and regression coverage. No schema changes.
