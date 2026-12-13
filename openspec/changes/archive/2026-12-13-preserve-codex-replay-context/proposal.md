# Proposal

## Why

The general replay validator deliberately excludes native Codex context. Dropping reasoning or rejecting every agent delivery can strand an otherwise complete conversation on an exhausted owner.

## What Changes

Add a separate Codex-to-Codex input projection. Keep the existing provider-neutral rules and the same-owner proof independent.

## Capabilities

### Modified Capabilities

- `responses-api-compat` gains native history validation for a separately authorized account change.

## Impact

The projection operates on request data in memory. It needs no new persistence, settings, or provider support.
