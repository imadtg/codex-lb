## ADDED Requirements

### Requirement: Portable native histories survive a build swap without a branch hint

When a native HTTP bridge full resend names a thread, lacks explicit anchors and its ordinary lookup is absent or has a mismatched prefix, the proxy SHALL permit fresh replay from one exact completed internal branch in the same API key scope after validating all client input and tool settlement. Discovery MUST NOT supply an account, response ID or stored content. It MUST retain durable duplicate dispatch protection and return ordinary upstream-compatible turn state.

#### Scenario: Upstream completed a compacted model change

- **WHEN** the client resends that branch with completed output and new input after switching to downstream without a turn token
- **THEN** the fresh dispatch preserves the validated client history without the stale anchor
- **AND** switching back to upstream permits continuation using the returned token

#### Scenario: Evidence cannot establish a safe handoff

- **WHEN** matching branches are ambiguous, the prefix differs, pending tools are unproven, or the request has a file, conversation, explicit response or turn token
- **THEN** history discovery cannot authorize a fresh dispatch

#### Scenario: Evidence storage fails

- **WHEN** the branch lookup fails or the recovered operation cannot be persisted
- **THEN** the proxy returns an error before dispatch and does not retry over raw HTTP

#### Scenario: Recovered turn loses its connection

- **WHEN** an identical request arrives after restart and the original dispatch has uncertain status
- **THEN** the proxy must not dispatch it again without proof of rejection

### Requirement: Completed search context survives native replay

Native bridge replay SHALL retain completed web query actions and paired client tool searches with a query and local declarations in order. Search context MUST NOT prove a completed answer, settle direct calls or carry account-bound references.

#### Scenario: A complete search precedes an answer

- **WHEN** validated search records precede a retained answer and follow-up in a verified resend
- **THEN** the replay retains the searches without response item IDs

#### Scenario: Search history is incomplete or unsafe

- **WHEN** search calls are unfinished, unpaired, mismatched or include bound state
- **THEN** the native projection declines the replay

### Requirement: Native model changes preserve developer instructions

A verified native full resend after owner loss SHALL retain consecutive plain developer messages between a completed final answer and one new user message. Instructions MUST NOT substitute for a final answer, a user turn or outstanding tool results.

#### Scenario: Model change supplies new instructions

- **WHEN** the owner is unavailable before dispatch and the exact history ends in a final answer, plain developer instructions and a user turn
- **THEN** the replacement receives the instructions in order without the old response anchor

#### Scenario: An incomplete turn resembles a model change

- **WHEN** commentary replaces the final answer or the new user message is absent
- **THEN** developer messages cannot authorize recovery
