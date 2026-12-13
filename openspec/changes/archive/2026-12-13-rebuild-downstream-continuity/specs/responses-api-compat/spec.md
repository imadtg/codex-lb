## ADDED Requirements

### Requirement: Local Codex compaction can start a fresh HTTP bridge generation

When initial selection rejects a shorter, self-contained Codex local text restart with conflicting or unavailable ownership, the bridge SHALL permit one fresh selection without the old response or session affinity. It MUST retain the client text, instructions, tools and API-key restrictions. This exception MUST NOT load prior content into the fresh request or delete the predecessor.

#### Scenario: Local summary returns after a bridge bypass

- **GIVEN** a completed bridge history and an unanchored shorter input containing Codex developer context, user text and a local compaction summary
- **WHEN** the original owner conflicts with session affinity or is unavailable before dispatch
- **THEN** the fresh request carries the self-contained context and no prior response reference
- **AND** its completion can be continued on the replacement

#### Scenario: Ordinary truncation is insufficient

- **WHEN** a shorter request lacks the local summary shape, names a previous response, has a pinned file or contains unverified tool state
- **THEN** the bridge MUST NOT use local compaction recovery

### Requirement: Verified pre-acceptance quota handoff

The bridge SHALL allow one replacement dispatch on a different eligible account after a definitive pre-creation quota rejection of a durably fenced, verified portable resend. It MUST preserve the operation identity, retained input and external settlement ownership.

#### Scenario: Quota rejected before acceptance

- **WHEN** an owner rejects a verified full resend for quota before creation or visible output
- **THEN** the bridge may rebind the operation once and send its portable history without the stale anchor

#### Scenario: Unsafe quota replay is refused

- **WHEN** a response was accepted, output became visible, another request is pending, the operation is unfenced or a file pins the request
- **THEN** this handoff MUST NOT dispatch a replacement

### Requirement: Completed native threads survive a bridge handoff

The bridge SHALL publish a completed model or recovery fork as a routing hint in the same owner-fenced transaction as its response. The hint MUST be scoped to the API key and the original process and thread identity. It MUST NOT override an explicit response or turn token, resurrect a detached owner, or replace a live recovery lease.

#### Scenario: A client omits the turn token after recovery

- **WHEN** the next unanchored request uses the same process, thread and API key
- **THEN** it can continue on the completed replacement
- **AND** another API key or thread cannot access that hint

#### Scenario: A replacement rejects the request

- **WHEN** a provisional replacement explicitly rejects the request for exhausted usage before creation and no sibling is pending
- **THEN** the bridge may restore the previous turn alias only while the provisional registration remains current
- **AND** acceptance, ambiguous transport loss or visible output MUST NOT permit that rollback

#### Scenario: Upstream denies an injected response ID

- **WHEN** a native thread's latest injected anchor is explicitly denied
- **THEN** the bridge removes the denied ID and alias under the existing owner and response fences
- **AND** preserves the completed input count, fingerprint and manifest for a later verified client resend
- **AND** a new completion, ownership change or explicit retirement cannot inherit that proof
