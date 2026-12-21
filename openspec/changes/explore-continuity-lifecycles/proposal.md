## Why

A successful turn can hide a lost transcript or a missing resume action. The existing generator does not control the order of writer cancellation, durable ownership changes and client restarts.

## What Changes

- Generate reproducible schedules around database commits and HTTP commitment.
- Check isolation, replay and real client recovery separately.

## Capabilities

### Modified Capabilities

- `responses-api-compat` adds lifecycle coverage to offline verification.

## Impact

Local lab scripts, tests and documentation only. No changes to proxy behavior or installed clients.
