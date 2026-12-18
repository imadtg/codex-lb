## Why

Native Codex loses the reset when quota follows creation slowly or just after the first text. An unsafe search handoff can leave a committed but empty 200 when the bridge describes a known refusal as a transport outage.

## What Changes

- Inspect a bounded response prefix for an accepted quota failure.
- Return a specific ownership error when the bridge cannot relocate a rejected turn.
- Keep each rejected account on its own deadline and release a provisional owner only when the conversation is still empty.
- Extend offline testing across overlap, reconnects and account resets.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers native error delivery and offline verification.

## Impact

HTTP bridge, native SSE startup, developer benchmark and documentation. No migrations or configuration changes.
