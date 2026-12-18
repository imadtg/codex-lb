## Context

An explicit action allowlist prevents unrecognized references from crossing accounts.

## Goals / Non-Goals

Keep the recorded query and page actions in order. Replaying a record does not run a tool or recover hidden page contents.

## Decisions

Validate the action without rewriting it. Require a nonempty query or query list for search and a credential-free absolute HTTP(S) URL for page actions. Require a pattern for find. Avoid a generic URL policy change.

## Risks / Trade-offs

Future fields can still prevent handoff. Extend coverage with observed shapes before accepting them.
