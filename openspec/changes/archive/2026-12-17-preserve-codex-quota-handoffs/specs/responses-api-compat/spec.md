## ADDED Requirements

### Requirement: Native identity metadata and quota continuity

Native Codex replay SHALL accept a nonblank string `client_metadata.root_turn_id` alongside the existing turn IDs and retain it on the wire. Transport paths SHALL distinguish definitive pre-acceptance usage refusal from accepted, ambiguous or owner-bound work. Metadata MUST NOT authorize replay independently.

#### Scenario: Verified follow-up with a root turn ID
- **WHEN** a portable complete follow-up with a root turn ID receives a definitive subscription refusal before acceptance
- **THEN** existing handoff policy can select a different eligible account with the original metadata and validated history

#### Scenario: Unsafe movement is denied
- **WHEN** metadata is invalid or unknown, history is incomplete, a file pins the owner, or the turn has been accepted
- **THEN** the native proof does not authorize cross-account replay

### Requirement: Preserve the terminal usage refusal across attempts

When eligible replacements run out after subscription refusals, Responses SHALL report the earliest known eligible reset, including the last account. Before HTTP commitment a terminal refusal SHALL return 429 with type and code `usage_limit_reached` and any valid `resets_at`. Committed streams and WebSockets MUST preserve structured failure evidence without redispatch. Local capacity, ambiguous transport, owner conflicts and unrelated errors MUST keep their classifications.

#### Scenario: Replacement unavailable
- **WHEN** the single eligible account rejects a portable follow-up for usage and selection finds no replacement
- **THEN** the original subscription refusal and reset survive

#### Scenario: Earlier reset on either account
- **WHEN** eligible accounts reject a turn for subscription exhaustion in either order
- **THEN** the terminal refusal includes the earliest known eligible reset and never invents a reset from backoff

#### Scenario: Late rejection
- **WHEN** upstream accepts a turn before refusing it for usage
- **THEN** its terminal failure remains in stream and no replacement is dispatched

#### Scenario: Refusal without an explicit code
- **WHEN** the replacement returns a recognized subscription refusal through its error type or an unambiguous usage message alone
- **THEN** the client receives the same subscription classification and earliest valid deadline as for a coded refusal
- **AND** an explicit unrelated code or a local capacity denial remains authoritative

#### Scenario: Committed native Codex stream
- **WHEN** a native Codex HTTP stream identified by the client or the Codex turn marker receives a subscription failure after headers have been sent
- **THEN** the proxy SHALL send a terminal `response.failed` with code `insufficient_quota`, type `usage_limit_reached`, any known response ID and any valid reset timestamp
- **AND** public Responses clients keep their ordinary usage error code

#### Scenario: Replacement succeeds
- **WHEN** a healthy alternative completes a verified follow-up
- **THEN** the earlier rejection does not alter that response or a later request
- **AND** the rejected attempt cannot consume an additional API key reservation
