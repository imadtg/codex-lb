## Context

Native output can contain text separators, result IDs and local developer updates. None can prove prior output.

## Goals / Non-Goals

Keep the wire order while checking the exact pending calls. Generic replay and durable prefix matching remain unchanged.

## Decisions

Ignore blank text-only segments only in validation. Allow stripping a result ID only when the client repeats the complete matching call with its durable identity in the suffix. Require the existing manifest check and accept only validated context after results.

## Risks / Trade-offs

Unknown client metadata, a changed prefix, or an incomplete batch can still block a retry. Prefer that refusal to dispatching with lost context.
