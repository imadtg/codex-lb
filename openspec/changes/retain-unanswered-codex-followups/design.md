## Context

A full resend can grow after refusal even when no response has been added. A prefix length and an item count alone do not establish portability.

## Decisions

Validate the contiguous tail of user messages and developer updates as one group. Omit only validated developer updates from the settlement proof. Preserve every item on the wire under the existing projection. Require an empty manifest and an answer beyond the stored prefix. A plain update requires a final answer. Leave all ownership and dispatch decisions unchanged.

## Risks

Crossing a tool call, summary or incomplete answer could authorize the wrong history. Stop the scan at any other role and require the direct answer boundary. Keep malformed controls and account-owned inputs out. Test failure and success through request routes.
