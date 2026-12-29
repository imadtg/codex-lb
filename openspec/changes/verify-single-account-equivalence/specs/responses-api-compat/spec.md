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

#### Scenario: Scheduled recovery with an unanswered request
- **WHEN** the pool refuses a portable request before acceptance and a member becomes usable
- **THEN** the verifier SHALL distinguish retained requests and context updates from fresh input, check the scheduled client run through completion and require one dispatch at or after the earliest usable reset with the original ordered history available to the recipient
- **AND** the verifier SHALL distinguish actual client input from synthetic updates and simulated quota from live provider observations

#### Scenario: Compare the same actions at both layers
- **WHEN** a generated portable conversation runs in virtual time and through the packaged clients
- **THEN** both executions SHALL use the same replayable user and environment schedule and compare completion, ordered history, action counts, recipient and reset against one logical account
- **AND** the verifier SHALL reject missing observations, disagreement between implementations and shared violations, recording enough synthetic evidence for replay without credentials or raw client payloads

#### Scenario: Bounded local verification
- **WHEN** a local campaign samples conversations for real-client comparison
- **THEN** it SHALL prioritize reproducible failures and varied interactions, retain the seed and independent outcomes of every attempted check, and distinguish partial or interrupted work from a completed pass
- **AND** it SHALL separate simulated time from completed client comparisons and use isolated test state

#### Scenario: Amortized packaged client checks
- **WHEN** the reference verifier groups multiple comparisons in one test process
- **THEN** each seed SHALL still run its own isolated control and pool through unmodified clients with real clocks, fresh state and the same outcome checks
- **AND** missing, duplicated or interrupted evidence and process failures SHALL block a pass

#### Scenario: Compare accelerated packaged clients with reference execution
- **WHEN** an operator opts into client acceleration
- **THEN** the verifier SHALL isolate clocks and restore only disposable synthetic client state, retain real watchdogs and let the packaged client perform its own continuation
- **AND** an equivalence claim SHALL require complete successful reference and accelerated outcomes for the same schedules, including history, action counts, recipient, reset policy and dispatch at or after the displayed deadline
- **AND** it SHALL distinguish skipped idle time from real elapsed time and keep reference checks available without acceleration dependencies

#### Scenario: Generated environmental changes
- **WHEN** independent changes to user input, provider progress, client state, connectivity or member availability affect a generated turn
- **THEN** the verifier SHALL check eligibility, earliest usable reset, preserved history and safety against independent expectations and distinguish unsupported schedules from executed evidence
- **AND** a defect detection claim SHALL identify the tested layer, record exceptions separately and retain the input needed to reproduce a discrepancy

#### Scenario: Reuse isolated clients
- **WHEN** comparing persistent clients or branching at a completed synthetic turn
- **THEN** the verifier SHALL prevent cross-thread reuse of actions and results, check the exact completed prefix and judge each continuation against the same cold contract
- **AND** a failed restore, stale response, missing evidence or extra action SHALL block certification

#### Scenario: Spend a verification budget
- **WHEN** selecting work by incremental coverage and measured cost
- **THEN** the verifier SHALL retain independent cold controls, distinguish replay from blind sampling, and record attempted schedules separately from completed comparisons
