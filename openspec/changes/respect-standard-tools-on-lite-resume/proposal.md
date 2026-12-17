## Why
Codex may lose model metadata during resume. It sends standard tools alongside an earlier Lite bundle. Forcing the Lite marker makes the provider reject web search.

## What Changes
- Separate preservation of historical bundles from transport selection.
- Normalize only a redundant copy of the initial Codex developer text on an unanchored full resend.

## Capabilities
### Modified Capabilities
- `responses-api-compat` handles switching between Lite and standard tools.

## Impact
Request normalization, model enforcement and HTTP and WebSocket transport signals.
