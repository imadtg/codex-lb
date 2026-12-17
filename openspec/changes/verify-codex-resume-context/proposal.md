## Why
After a catalog transition, Codex sends a completed answer followed by developer context and a new user message. A verified history can still fail relocation on the context or a boolean web search control.

## What Changes
- Validate the answer and trailing control boundary once, retaining the controls on the wire.
- Exercise the resume path with synthetic failures, Codex and T3 recovery checks.

## Capabilities
### Modified Capabilities
- `responses-api-compat` recognizes bounded native follow-up context.

## Impact
Native replay validation, test clients and operator evidence. No new settings.
