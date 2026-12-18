## Why

An accepted HTTP stream can fail after its headers have gone out. Codex 0.178.0 drops the reset from its quota error. Custom providers cannot use the ChatGPT account read and their usage URL reports monthly USD spend.

## What Changes

Offer an opt-in, authenticated read of a failed native turn's reset. Allow these clients to start streaming without waiting for a quota failure. Provide a standalone Codex stdio launcher for T3 and retain existing clients' behavior.

## Capabilities

### Modified Capabilities

- `responses-api-compat` covers the native recovery signal.

## Impact

Native HTTP only. No persistent storage, configuration change, direct WebSocket change or automatic re-execution.
