# Report an immediate Codex quota reset after response creation

Read ahead at most one event after creation within a short deadline. Transfer unfinished reads to the existing streaming cleanup owner. Do not infer a deadline for missing or stale evidence.

Codex discards the reset from an insufficient_quota SSE event. Its app-server reads usage windows from the HTTP response headers.

Rollback by reverting this change. No data conversion is required.
