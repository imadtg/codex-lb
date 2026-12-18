## ADDED Requirements

### Requirement: Recover the reset for an opted-in native Codex turn

Native HTTP clients opting into turn reset reads SHALL receive the original stream without the post-creation quota wait. Only the same authorized key, client, thread and turn MAY retrieve a confirmed future quota reset. A read MUST NOT expose hidden quota, resurrect stale evidence, change account health or resubmit work. Ordinary clients retain the bounded startup check.

#### Scenario: A late refusal

- **WHEN** a subscribed native turn fails after visible output and reports a future subscription reset
- **THEN** the client can read its reset after the stream terminates without repeating the accepted turn

#### Scenario: A receipt cannot be used

- **WHEN** the caller has a different scope, quota is hidden, evidence is expired, a new request superseded it or a failure is unrelated
- **THEN** no reset is disclosed and normal failure delivery continues

### Requirement: Keep Codex usage failures scoped to the affected turn

The optional stdio adapter SHALL preserve the original Codex failure classification and enrich only a matching usage failure with a verified reset time. It MUST NOT publish a synthetic global quota window or alter successful output.

#### Scenario: A reset lookup fails

- **WHEN** the read fails, times out or has no usable deadline
- **THEN** the client passes through the original failure unchanged
