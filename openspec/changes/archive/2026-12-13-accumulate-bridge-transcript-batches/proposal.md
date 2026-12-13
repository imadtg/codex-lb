# Proposal

## Why

A quiet bridge can make one database transaction per arriving token. The existing flush interval should allow a partial batch to accumulate while the writer is idle.

## What Changes

- Wait for the first full batch or its oldest event's deadline, then keep draining that operation fairly until its queue empties.
- Keep terminal drains immediate. Prevent replay after cancellation interrupts a write.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `responses-api-compat` governs when HTTP bridge transcript batches become eligible for persistence.

## Impact

Only the in-memory transcript writer for row and chunk spools changes. The schema, settings and terminal delivery contract stay the same.
