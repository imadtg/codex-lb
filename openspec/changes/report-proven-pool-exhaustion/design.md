## Context
An owner may be saturated even when another account is ready. A continuity constraint cannot prove exhaustion.

## Goals / Non-Goals
Report only a measured future pool reset. Do not change dispatch, grant access or move an anchor.

## Decisions
Use the selector's scoped usage snapshot before any owner narrowing. Preserve owner failures when a ready, unknown or out-of-scope account prevents a conclusion. Never derive a deadline from error text.

## Risks / Trade-offs
A scheduled retry can still require a fresh client transcript. Pool availability is not evidence of continuity.
