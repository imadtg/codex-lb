## Context
A single rejection previously marked the entire encrypted history for removal.
## Goals / Non-Goals
Never erase a summary to obtain a successful response. Keep the existing bounded reasoning retry.
## Decisions
Filter by item kind before recording and looking up digests. A digest match alone cannot justify deleting a summary.
## Risks / Trade-offs
An unreadable summary can still block continuation. The client must supply complete history or replace it.
