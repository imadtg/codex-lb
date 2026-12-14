## Context

A retiring bridge can send an empty success. A rejected proxy-generated reference can strand an otherwise recoverable full turn.

## Goals / Non-Goals

Adapt upstream #2818 for the downstream bridge. Retry a verified full resend on its account and replace a retiring connection before dispatch. No new public API.

## Decisions

Snapshot the reference, prefix, pending calls and completed outputs under the lifecycle lock. Preserve operation fencing and quota handoff across the retry. A subsequent completed operation invalidates older replay evidence. A client reference carries its own ownership contract.

## Risks / Trade-offs

A repeated dispatch can duplicate work. Require proof before redispatch and test refusal paths.
