## ADDED Requirements

### Requirement: Codex native replay preserves validated context

A separately authorized Codex subscription account handoff SHALL preserve the order and content of validated encrypted reasoning, compaction, agent delivery, local tools and messages. It SHALL remove response item identifiers and retain tool call identifiers. This projection MUST NOT relax the generic provider-neutral replay rules or grant a retry by itself.

#### Scenario: Agent delivery follows a completed tool batch
- **WHEN** a verified resend exactly settles the recorded tool batch and includes a plaintext agent delivery or a text envelope followed by its encrypted part
- **THEN** the native projection retains the delivery and the complete batch

#### Scenario: Missing or ambiguous tool settlement
- **WHEN** a result is missing, duplicated, out of order, or used to settle a different recorded call
- **THEN** reasoning, commentary and follow-up input cannot authorize the handoff

#### Scenario: Unanchored native summary
- **WHEN** an unanchored client supplies a self-contained user summary, developer instructions and validated local tool declarations
- **THEN** the native projection preserves the instructions, summary and tools without importing history from a different session

#### Scenario: Bound or malformed native input
- **WHEN** a request retains an account-bound handle, an unknown input shape, or invalid encrypted context
- **THEN** the native projection declines the request
