## ADDED Requirements

### Requirement: Compare pooled turns with one logical account

The offline verifier SHALL compare eligible turns with the result available from one logical account. It MUST report unnecessary stops, incorrect deadlines, changed history, repeated side effects and ownership violations. It MUST distinguish model transitions, production decisions, route executions, client outcomes and external observations.

#### Scenario: Equivalent failures
- **WHEN** an intrinsic input or provider failure occurs in both the single-account control and the pooled path
- **THEN** the verifier excludes the shared failure from pooling defects and detects unilateral or changed failures

#### Scenario: History and time
- **WHEN** a seeded campaign uses a recorded distribution
- **THEN** it preserves the joint prefix and suffix weights, varies timing and overlap, reports synthetic assumptions and permits replay of failing examples

#### Scenario: Evidence boundaries
- **WHEN** real implementations or independent challenges are unavailable or inconclusive
- **THEN** missing evidence cannot certify equivalence, detection rates or elapsed years of production use

#### Scenario: Safety
- **WHEN** a handoff would violate an ownership fence or repeat work after acceptance
- **THEN** the verifier requires the proxy to avoid the unsafe dispatch even with spare capacity
