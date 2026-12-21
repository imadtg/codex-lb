## ADDED Requirements

### Requirement: Reproducible continuity stress checks

The offline verifier SHALL exercise retained account state, combined replay histories and committed stream errors against production functions with reproducible seeds. It MUST distinguish measured checks from simulated elapsed time and fail on missing required coverage or unexpected outcomes.

#### Scenario: Earlier build lacks a required behavior
- **WHEN** a historical control runs the same generated cases as a clean candidate
- **THEN** detection requires the expected mismatch and a replayable witness, and an execution failure is inconclusive

#### Scenario: A new sequence fails
- **WHEN** a generated sequence disagrees with the contract
- **THEN** the report identifies the seed, step and violated rule without recording conversation contents

### Requirement: Keep the identity of a started response on raised failures

When converting an HTTP stream exception without a provider response ID, the proxy SHALL reuse the response ID observed at creation. It MUST retain an explicit provider ID and refuse a conflicting turn receipt.

#### Scenario: A refusal is raised after output
- **WHEN** the subscribed stream delivers creation and text before a measured quota exception without its own ID
- **THEN** the terminal uses the original response ID and the scoped receipt carries its reset without another dispatch
