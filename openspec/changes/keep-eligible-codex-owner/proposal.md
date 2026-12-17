## Why

After a restart, a healthy account can reject a response ID injected by the proxy. Excluding that account can leave only exhausted accounts and send Codex a false quota error.

## What Changes

- Keep the account eligible for one verified native full-history resend when only the injected reference failed.
- Keep quota, ownership, file, operation and visible-output safeguards.

## Capabilities

### Modified Capabilities

- `responses-api-compat` handles rejection of a proxy-injected native anchor without inferring account exhaustion.

## Impact

Native HTTP bridge recovery and real-selector tests. No schema or configuration changes.
