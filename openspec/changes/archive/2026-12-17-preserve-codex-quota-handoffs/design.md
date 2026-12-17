## Context

History portability and a subscription refusal are independent facts. A request may be safe to move only before acceptance. The client needs a structured failure if selection ends.

## Decisions

Validate native identity fields separately from generic provider-neutral evidence. Keep ownership, history proof, excluded accounts and settlement in their existing transport owners. Use request-scoped refusal evidence with the earliest known eligible reset across accounts. Retain the selector’s latest blocking reset within each account. Convert a first terminal refusal while headers remain available. Preserve committed streams and never replay accepted work.

## Risks

Treating every 429 as subscription exhaustion would hide capacity errors. A stale refusal must not replace a later unrelated error. Test both refusal orders, unknown resets, independent turns and success on a replacement.

## Client behavior

A typed HTTP 429 lets Codex convey the deadline to its caller. After a stream starts, Codex retries a `rate_limit_exceeded` failure by default. Its `insufficient_quota` code terminates the turn and preserves the usage classification. The proxy retains the reset in the event. Codex can replace the message with a generic billing explanation and omit the reset in its app-server notification. An existing usage snapshot can still supply the clock time to a scheduling client.
