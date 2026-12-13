# Design

## Context

An agent can finish after a tool result. Its delivery is fresh input and cannot settle a missing call. A compacted conversation can also arrive as a new set of user and developer messages with local tool declarations.

## Goals / Non-Goals

Preserve provider-recognized context when an independently authorized move is possible. Leave generic cross-provider replay, account selection, retry limits and durable state untouched.

## Decisions

Validate native additions separately and reuse the existing payload and tool checks for the rest. Keep the proof view separate from the submitted items. For example, reasoning before a call stays in the submitted input even though it supplies no evidence of tool settlement.

## Risks / Trade-offs

A recognized encrypted record may still be declined by the receiving account. An unsupported record must not cause the bridge to invent text or silently discard tool results. This projection alone grants no authority to rebind a session.
