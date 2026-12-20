## ADDED Requirements

### Requirement: Preserve a proven pool reset when a continuity owner is unavailable

Before dispatch the native HTTP bridge SHALL expose HTTP 429 with `usage_limit_reached` and the earliest measured future pool reset when hard affinity fails and independent usage evidence proves exhaustion of the entire authorized model pool. This MUST NOT authorize replay, release ownership or turn an isolated owner failure into a quota signal.

#### Scenario: An unverifiable resend with an exhausted pool
- **WHEN** a changed history requires the old owner and every eligible account has measured exhaustion
- **THEN** the client receives the scoped pool deadline without dispatch

#### Scenario: An unavailable owner with a ready or unmeasured peer
- **WHEN** the history cannot move and the authorized pool lacks proof of exhaustion
- **THEN** the bridge retains the ownership failure and provides no reset
