## Why

Upstream can complete a model change on a separate bridge session without writing a downstream thread hint. An unanchored full resend can then reach an older owner after a build swap.

## What Changes

Preserve completed search records and verify model-switch instructions after owner loss. Recover portable native input using one verified completed branch. Test both directions with the same disposable store and verify retry safety after uncertain delivery.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `responses-api-compat` covers native unanchored recovery across builds.

## Impact

HTTP bridge, durable lookup and regression runner. No schema, settings or client changes.
