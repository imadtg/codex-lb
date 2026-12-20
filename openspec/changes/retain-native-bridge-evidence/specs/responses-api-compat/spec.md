## ADDED Requirements

### Requirement: Preserve native evidence through bridge transitions
For verified native model changes, the proxy SHALL retain plain inline developer instructions in order between a completed final answer and a new user message when no tool calls are outstanding. A same-instance ownership advance MUST NOT make an incomplete event spool replayable.

#### Scenario: Unannotated instructions follow a final answer
- **WHEN** an exact native resend has an empty pending manifest, a final answer, plain developer messages without IDs and a new user message
- **THEN** the replacement receives those messages in input order with unchanged top-level instructions

#### Scenario: A cancelled in-flight batch crosses an ownership advance
- **WHEN** a same-instance successor takes ownership while an operation batch is writing and the write is cancelled
- **THEN** terminal settlement is required and the partial transcript cannot be finalized
