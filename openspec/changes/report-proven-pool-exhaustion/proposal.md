## Why
A continuity refusal can mask independently proven subscription exhaustion. A client receiving a 502 has no reset on which to schedule its next request.

## What Changes
- Preserve the scoped pool deadline on pre-dispatch hard affinity failure without weakening replay validation.
- Exercise the public route with independent history and availability changes.

## Impact
- Responses HTTP bridge error reporting. No settings or storage changes.
