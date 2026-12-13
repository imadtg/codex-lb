## Why

Codex can replace a long history with a self-contained summary while the HTTP bridge still remembers a longer prefix from before an image or size bypass. The next request can fail repeatedly despite available capacity. A definitive quota rejection can also strand a verified continuation before any output.

## What Changes

- Distinguish a fresh, text-only local compaction from an incomplete resend at owner selection.
- Reuse the existing isolated HTTP recovery lane for that case and for verified pre-acceptance quota rejections.
- Retain upstream storage, protocol, API-key scope and error contracts for ambiguous or pinned work.

## Capabilities

### Modified Capabilities

- `responses-api-compat` governs continuity and account selection on Codex HTTP follow-ups.

## Impact

HTTP bridge selection, upstream event handling and regression coverage. No new setting, schema, dashboard route or client extension.
