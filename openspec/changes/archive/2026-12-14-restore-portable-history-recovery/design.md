## Context

A model change can isolate the new conversation on a branch whose key the client does not know. Only the initial thread may be found on restart.

## Goals / Non-Goals

Preserve a verified client history and support the same upstream tip in either direction. Avoid reconstructing a conversation from stored data or treating similar history as ownership.

## Decisions

Check exact proper prefixes of native input against completed internal branches in the same key scope. Reuse the existing replay validator for the whole envelope and tool settlement. Use a fresh bridge without the old anchor, scope the operation to the client and keep ordinary turn-state publication. Test with distinct processes and a shared disposable database.

## Risks / Trade-offs

Identical or incomplete evidence must leave normal ownership checks intact. Bound result sizes and hash prefixes incrementally. Explicit references, missing settlement evidence and uncertain retries remain protected.

Retain completed web queries and matched client tool searches only in validated native histories. They contribute no evidence of completion. Keep generic provider projection unchanged.

Retain consecutive plain developer messages only between an explicit final answer and one new user turn. An exact model-transition prefix can validate this shape when its owner is unavailable.
