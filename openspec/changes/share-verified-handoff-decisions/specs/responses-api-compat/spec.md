## ADDED Requirements

### Requirement: Share the verified native handoff decision

A native full resend SHALL require a verified prefix, ordered tool settlement and validated native controls. Missing evidence, visible output, account-bound files and unsettled tools MUST prevent a fresh move. A rejected native proof MUST NOT fall back to a weaker projection.

#### Scenario: Verified transcript moves

- **WHEN** the account declines before acceptance and the verified history includes an earlier answer
- **THEN** the replacement receives the complete validated input without the old response anchor.
