## Context

A client may legitimately replace its input after compaction. In two observed turns the next request contained 23 and 36 items against 91 and 53 saved items. They had a developer tool bundle, text instructions, user history and a Codex summary. Counting or hashing the old prefix cannot establish that this is an ordinary full resend.

## Goals / Non-Goals

Preserve useful client context and ordinary same-owner dispatch. Do not rewrite a conflicting owner record, recover an arbitrary delta, or make a fork-specific token necessary.

## Decisions

Treat only a self-contained local text restart as fresh input on a pre-dispatch conflict or owner loss. The summary convention classifies the shape. It grants no access to another conversation, stored text or upstream reference. Apply independent structural and payload validation and use upstream's fresh-session path. Retain explicit owner and pending-work guards. For quota handoff use the durable operation identity and existing replacement code only before acceptance. Avoid reimplementing upstream's durable transcript join, which is still under development.

## Risks / Trade-offs

A changed summary template can disable this narrow fallback. A shortened list on its own cannot authorize a retry. Tests cover both controls, retained follow-ups and the original failure. The source install and the storage format stay compatible with the selected base.

## Continuing a replacement

The generated fork key is internal. A client can keep its first token throughout a turn or omit the token altogether. A completed fork publishes a scoped thread hint through the existing alias table. Exact response and turn resolution stays authoritative. A model fork can yield an alias under the existing lease rules. A live recovery fork remains protected by the database predicate.

A definitive rejection of a provisional replacement can roll back its own turn registration. The prior injected response ID may already be invalid. Its completed input fingerprint and tool manifest remain useful for checking the next client resend, independently of the denied ID. Ordinary eventless resets and account changes still discard the proof.
