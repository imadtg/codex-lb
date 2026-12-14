## ADDED Requirements

### Requirement: SQLite snapshot generation writes share local writer admission

The analytical snapshot scheduler SHALL use the shared file-backed SQLite writer section for generation claims, publication and failure settlement. It MUST retain database lease checks and MUST release the writer before collecting dashboard or report data.

#### Scenario: A bridge writer is active

- **WHEN** a generation claim queues behind a local writer
- **THEN** it waits before starting the transaction and verifies the lease after admission
- **AND** cancellation while waiting leaves no pending claim

#### Scenario: A collector is slow

- **WHEN** a generation has been claimed and data collection is in progress
- **THEN** other local writers can enter before publication
