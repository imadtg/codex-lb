## Why

A silent walk through a pool can outlast the ordinary HTTP startup probe. A public client then receives an HTTP 200 stream for a refusal that could still have been returned as a 429 with a reset.

## What Changes

Use the existing silent refusal wait for admitted public bridge requests. Keep one deadline across accounts. Exercise provider latency and header commitment in generated journeys.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers the first heartbeat and the status of a silent refusal.

## Impact

Subscription Responses bridge startup and offline verification. No new settings, migrations, client modifications or replay permissions.
