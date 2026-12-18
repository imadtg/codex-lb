## Why

A retry after subscription exhaustion can incorrectly return no_accounts when the pool also holds expired credentials.

## What Changes

Use the same credential eligibility check when routing and when deciding whether every usable account is spent.

## Capabilities

### Modified Capabilities

- `responses-api-compat` keeps the reset available on subsequent requests.

## Impact

Shared account selection and client regressions. No migration or new setting.
