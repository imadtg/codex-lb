## Context

A pool may reject a request before dispatch, refuse after acceptance, or have evidence of exhausted windows at selection. Each has a different safe client outcome.

## Goals / Non-Goals

Check the pooled service contract independently of account ranking. Scope exhaustive claims to a finite state graph. Explore larger sequences and real client behavior separately. No production or T3 settings edits.

## Decisions

Use a pure transition model with logical time and a separate production adapter. Enumerate states and labeled edges, sample longer traces, and shrink violations. Run the same checks against temporary source copies. Count a mutation as detected only on a behavioral mismatch. Retain missing or conflicting real observations as gaps.

## Risks / Trade-offs

Synthetic accounts cannot establish backend guarantees. Only opt-in synthetic probes use Free accounts. Never persist raw user traffic or credentials.
