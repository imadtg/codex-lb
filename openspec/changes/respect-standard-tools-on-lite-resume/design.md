## Context
Codex exec resume can send a new developer message ahead of the original bundle and identical developer text. On catalog recovery the extra copy disappears.

## Decisions
Keep the historical bundle in place. Use one predicate for the active mode. An explicit nonempty catalog takes precedence. An empty default carries no signal. Strip the extra developer item only on an exact recognized full-history shape. Never change client anchors or compare approximate text.

## Risks
A client can supply mixed tools intentionally. Preserve instructions and field order in all ambiguous cases. No database or deployment changes are required.
