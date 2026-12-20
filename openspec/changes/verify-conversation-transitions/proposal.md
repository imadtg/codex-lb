## Why

A warm conversation can disagree with a fresh request after a usage refresh. Account-only exploration cannot discover this or detect replay corruption.

## What Changes

- Check reusable sessions against refreshed usage and retain scoped reset evidence across owner exclusions.
- Prevent duplication of completed output when recovering an older anchor.
- Explore conversation and pool changes together and test late reset delivery with unmodified clients.

## Capabilities

### Modified Capabilities

- `responses-api-compat`: continuation, reset deadlines and offline verification.

## Impact

HTTP bridge, selection, protocol verification and isolated client tests. No database or operator configuration changes.

Include silent-session quarantine in generated continuations and retain proof across settled tool batches followed by additional turns.

Keep the native status open until first data or the heartbeat deadline for slow initial refusals. Separate these from failures after acceptance in the stock client gate.
