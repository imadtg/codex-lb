## Context

A declined response ID says nothing about account quota. The existing same-account test stub ignores exclusions.

## Goals / Non-Goals

Continue on an eligible account after rejection of an optimization. Preserve existing replay proofs and retry limits.

## Decisions

Use the existing neutral replay selection flag. Keep normal account health and scope checks. Do not force an account, add another dispatch or retry a rejected client anchor on its owner.

## Risks / Trade-offs

Repeat dispatch could duplicate tools. The existing operation fence, explicit rejection, pre-output and single-replay requirements remain mandatory.
