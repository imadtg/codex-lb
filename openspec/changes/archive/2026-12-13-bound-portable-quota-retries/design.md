## Context

Raw HTTP can surface quota while other accounts remain available after a large history bypasses the bridge.

## Goals / Non-Goals

Extend only definitive early quota failures on verified unanchored histories. Keep the ordinary retry policy for other errors. No new public API.

## Decisions

Use the existing native input validator, a complete conversation check and the current selector. Never infer portability from a quota error alone. Keep explicit owners, scoped resources, acceptance, visibility, deadlines and settlement boundaries. Bound the walk by distinct exclusions. No new setting or database change.

## Risks / Trade-offs

A repeated dispatch can duplicate work. Require proof before redispatch and test refusal paths.
