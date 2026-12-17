## ADDED Requirements

### Requirement: Native resume context after a completed answer
For a verified Codex history the proxy SHALL allow validated developer text and local tool bundles between the completed answer and final user while preserving it on replay. A boolean web search external access control SHALL be retained. Neither control SHALL count as an answer or tool settlement.

#### Scenario: Catalog fallback on quota handoff
- **GIVEN** an exact retained prefix followed by a completed answer, native developer updates and a user request
- **WHEN** an eligible alternate receives a pre-acceptance replay
- **THEN** the replay includes the updates and current web search options without the dead anchor

#### Scenario: Unproved context
- **GIVEN** only commentary, an unmatched tool call, an altered prefix or account-owned state
- **WHEN** the owner cannot continue
- **THEN** developer context alone does not authorize relocation
