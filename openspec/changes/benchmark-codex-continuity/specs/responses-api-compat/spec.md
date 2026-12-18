## ADDED Requirements

### Requirement: Reproducible offline continuity benchmark

The offline benchmark SHALL separate a versioned fixed workload from seeded exploration. It MUST report observed fault coverage, recoverable completion, safe refusals, reset evidence, retry counts and synthetic request latency. A missing observation MUST NOT count as verified recovery.

#### Scenario: A planned fault never runs

- **WHEN** the provider would reject a stale anchor but never receives one
- **THEN** the benchmark lists that injection as unexercised even if the conversation completes

#### Scenario: An adapter reports success despite unsafe replay

- **WHEN** an adapter resends accepted work, sends a foreign anchor or drops required history
- **THEN** the report identifies the unsafe case and its reproducible plan and the benchmark exits unsuccessfully

#### Scenario: A quota error arrives after acceptance

- **WHEN** a failed stream includes a reset time after response creation
- **THEN** the benchmark reports reset header visibility separately from the terminal event and checks for duplicate attempts
