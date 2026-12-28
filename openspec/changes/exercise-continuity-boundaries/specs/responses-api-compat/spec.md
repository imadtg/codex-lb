## ADDED Requirements

### Requirement: Observe recovery across storage, transport and client boundaries

The offline verifier SHALL exercise transaction cancellation, response interruption and consecutive relocations with reproducible schedules. It MUST check committed data through an independent connection, compare ordered history with an independent expectation and distinguish client delivery from provider execution.

#### Scenario: An interrupted write competes with a reader
- **WHEN** a writer is cancelled on either side of commit
- **THEN** the reader observes only committed events and the verifier checks whether the turn is replayable

#### Scenario: A stream is interrupted
- **WHEN** a generated cut occurs during response delivery
- **THEN** the verifier checks the delivered prefix, pending reads and retry or terminal outcome

#### Scenario: Successive account changes
- **WHEN** a conversation moves multiple times
- **THEN** the verifier compares retained messages, compactions and tool results at each hop and challenges unsafe variants

#### Scenario: Packaged client retries
- **WHEN** a disposable packaged client loses its connection before dispatch
- **THEN** the verifier observes the retry, checks provider attempts and verifies the persisted turn outcome

#### Scenario: Packaged conversation outcome
- **WHEN** the verifier runs a packaged T3 conversation
- **THEN** it MUST report the client outcome first, require exactly one expected final reply per completed turn and reject unexpected errors
- **AND** exhaustion MUST produce a usage failure on the refused turn with the first usable deadline or its stock next-minute representation and a working recovery action
- **AND** missing evidence or independent safety failures MUST prevent an overall pass

#### Scenario: Measuring detection
- **WHEN** a campaign compares its results with a fixed fault set
- **THEN** only an observed injection with a passing control and explicit failed check counts as detection

### Requirement: Verify recovery and exhaustion independently

The offline verifier SHALL check whether a replayable request can continue on authorized capacity, whether a retry crosses an ownership or acceptance boundary and whether a measured pool reset is the first usable deadline. It MUST distinguish incomplete historical observations from verified outcomes.

#### Scenario: Ordered refusals
- **WHEN** an eligible request encounters consecutive quota refusals before acceptance
- **THEN** the verifier requires continued dispatch to an available member or the earliest established reset across the exhausted pool

#### Scenario: Durable recovery
- **WHEN** a history proof is missing, ambiguous or belongs to a different scope
- **THEN** the verifier rejects recovery through that proof and checks the positive case under the correct scope

#### Scenario: Recorded workloads
- **WHEN** continuity records lack the candidate state or terminal outcome
- **THEN** the verifier can reuse aggregate shapes but cannot count the observations as correct or incorrect service outcomes

### Requirement: Carry verified quota refusals across eligible retries

Forced HTTP, verified bridge follow-ups and direct WebSocket retries SHALL retain the earliest measured reset across distinct subscription refusals before acceptance. An unanchored portable WebSocket turn or a durably fenced full bridge resend MAY exceed the generic single retry only on consecutive confirmed usage refusals from distinct accounts under the existing request budget and a finite attempt ceiling. Additional dispatch MUST respect ownership, authorization and settlement.

#### Scenario: A search projection becomes portable
- **WHEN** the ordinary HTTP retry removes provider bookkeeping from a complete history and the next accounts refuse for usage
- **THEN** the initial refusal participates in the pooled deadline without loosening the history validator

#### Scenario: A third account has capacity
- **WHEN** two distinct accounts refuse an eligible WebSocket turn for usage before accepting it
- **THEN** an authorized third account can complete it without resubmitting to either spent account

#### Scenario: Consecutive bridge refusals
- **WHEN** a durably registered follow-up with a verified complete history is refused by successive accounts before acceptance
- **THEN** the bridge MUST exclude spent accounts and rebind the same operation under its current owner fence before every additional dispatch, settling each attempt separately

#### Scenario: The failure changes
- **WHEN** the replacement returns an unrelated error or has already accepted the turn
- **THEN** the additional quota retry budget cannot authorize another dispatch or overwrite that outcome

### Requirement: Replay anonymous quota decisions

The proxy SHALL correlate candidate window evidence, selection, subscription refusals and the public outcome within a single bounded turn record on Responses HTTP and direct WebSocket paths. It MUST NOT include request content, tokens, raw identifiers or stable account labels in this record. Suppressed or incomplete observations MUST NOT be scored as confirmed outcomes. Recording MUST NOT alter delivery or routing.

#### Scenario: A replacement is refused
- **WHEN** distinct accounts in a replayable turn refuse before acceptance
- **THEN** the offline verifier compares the exposed quota deadline with the earliest measured opening and checks for unused candidate capacity

#### Scenario: Missing or restricted evidence
- **WHEN** the capture lacks a trustworthy terminal, complete candidate evidence or authority to move
- **THEN** replay distinguishes the uncertainty from a proven correct deadline or available spare

#### Scenario: Isolation
- **WHEN** turns share a client identifier or a connection
- **THEN** no account observation from one turn is attributed to the other

#### Scenario: Empty selection
- **WHEN** a scoped candidate is excluded before dispatch
- **THEN** the verifier SHALL distinguish observed filter reasons from a missing candidate and SHALL NOT infer available capacity from a usage sample alone

#### Scenario: Restricted owner and measured pool
- **WHEN** a restricted owner decision leads to a measured pool exhaustion result
- **THEN** replay SHALL compare the exposed deadline against the recorded authorized pool where independently sufficient and otherwise report the missing evidence

#### Scenario: Outcome coverage
- **WHEN** old and new records share a log
- **THEN** the verifier SHALL separate completed and non-quota outcomes from quota checks and SHALL NOT count an unverified outcome as a deadline match
