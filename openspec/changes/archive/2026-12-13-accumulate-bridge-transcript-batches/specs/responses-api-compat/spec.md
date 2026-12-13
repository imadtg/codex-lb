## ADDED Requirements

### Requirement: Accumulate the first HTTP bridge transcript batch

For both row and chunk spools, a nonterminal operation's first partial batch SHALL wait until the configured batch size is reached or the oldest queued event reaches the configured flush interval. Additional arrivals SHALL NOT reset the deadline. A ready backlog SHALL continue in bounded fair passes through its final partial batch. Explicit and terminal drains SHALL bypass the interval.

#### Scenario: Paced events share a write
- **WHEN** several events arrive before the first event's deadline without reaching batch size
- **THEN** the writer groups them in one ordered append when the deadline arrives, even without another event

#### Scenario: Burst drains through the tail
- **WHEN** enough events queue to fill a batch and leave a partial remainder
- **THEN** the writer drains the remainder without another interval wait while giving eligible sibling operations a turn

#### Scenario: A drain precedes the first deadline
- **WHEN** an explicit or terminal drain starts before a partial batch is due
- **THEN** the queued events are written in order before terminal persistence
- **AND** a previous background selection cannot flush a replacement queue early

#### Scenario: Cancellation interrupts an extracted batch
- **WHEN** the background writer is cancelled while appending a batch
- **THEN** the affected operation cannot finalize a complete transcript or replay partial history
- **AND** the terminal path retains its fallback settlement obligation
