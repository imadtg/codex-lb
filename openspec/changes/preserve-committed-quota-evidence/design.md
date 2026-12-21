## Decisions

Use the existing usage classifier and deadline conversion for frames and raised refusals. Keep ordinary API errors distinct from the terminal Codex representation. Leave provider passthrough and retry decisions alone. Recover deadlines through the existing short-lived receipt scoped to key, client, thread and turn.

## Risks

A terminal reset describes the refusal of this turn. Publishing it globally or replaying accepted work could mislead another conversation or duplicate an action. Reject mismatched response identities. Test missing deadlines and unrelated errors independently.
