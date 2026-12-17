## Why
An encrypted summary may be the only copy of the earlier conversation. A rejected request does not identify which item failed.

## What Changes
Keep summaries during reasoning recovery. Forward the provider error if removing reasoning cannot help.

## Capabilities
### Modified Capabilities
- `responses-api-compat` protects summary items on the HTTP bridge.

## Impact
Both bridge endpoints and their in-memory rejection cache. No storage changes.
