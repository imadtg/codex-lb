## ADDED Requirements

### Requirement: Retain content-free continuity diagnostics

Offline continuity diagnostics MUST report classification outcomes without emitting request contents or credentials. Online decision evidence MUST use bounded categories and MUST NOT expose history, credentials or account identifiers.

#### Scenario: Private input fails classification

- **WHEN** an unsupported field carries private content
- **THEN** the report identifies the failed check and omits both the supplied name and value.
