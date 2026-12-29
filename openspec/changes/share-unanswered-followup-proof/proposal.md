## Why

Ordinary Responses requests now retain inline developer updates across chained turns. After quota refusal the HTTP bridge can mistake an update for a missing answer, duplicate the answer on reconnect or deny a usable replacement.

## What Changes

Share the unanswered message check between native Codex and ordinary durable Responses resends. Keep Lite and tool settlement rules intact.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers ordinary inline updates during recovery.

## Impact

HTTP bridge classification, generated route and replay checks. No new settings, schema or retry paths.
