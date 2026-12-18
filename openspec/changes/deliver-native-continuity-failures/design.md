## Context

Codex 0.178.0 reads HTTP quota windows from headers. An isolated run ignored an SSE rate-limit event and replaced the message for insufficient_quota. A generic error caused repeated submissions.

## Goals / Non-Goals

Preserve the original accepted response and exact stream order. Do not use an invented reset, change ownership or wait on a whole generation.

## Decisions

Bound startup by a single deadline and a short event prefix. Stop on the second text delta or other substantive output. Keep one pending read for stream teardown. Identify the known refusal at the owner decision instead of classifying all upstream outages as local. Preserve the original benchmark as a comparable baseline.

## Risks / Trade-offs

A very late reset cannot change committed headers. Check delayed and visible quota with the installed client. Isolate synthetic recovery exercises from operator state.

The reset benchmark exposed two effects of in-place retry. Health handling remained marked complete on a different account, and only that final attempt supplied the HTTP reset. Keep first-refusal evidence on the retried request and combine only the outgoing quota error. Settlement still uses each individual refusal.

A refused fresh session can also reserve its last account after both refusals. Retire that provisional owner only during a fenced release. Require no accepted response, turn, input fingerprint, operation, pending tool, recovery or alias. Preserve ordinary lease release and shutdown draining.
