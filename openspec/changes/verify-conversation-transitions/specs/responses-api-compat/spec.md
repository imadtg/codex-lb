## ADDED Requirements

### Requirement: Consistent continuation after a usage refresh
Portable conversations MUST respect confirmed exhaustion on warm sessions. Temporary replay exclusions MUST NOT hide an earlier confirmed reset within the authorized pool. Restoring a verified prefix MUST preserve completed visible output exactly once.

#### Scenario: Reusing a socket after refreshed usage
- **WHEN** a portable request follows confirmed exhaustion of the warm owner
- **THEN** selection uses eligible capacity or reports the earliest measured reset among authorized usable accounts when all are exhausted

#### Scenario: Return after a transport switch
- **WHEN** a client resends the complete transcript with a completed reply after intervening direct requests
- **THEN** reconstruction includes the original reply exactly once or refuses an unverifiable replay

### Requirement: Combined conversation and pool exploration
The offline verifier SHALL exhaust its declared finite conversation and pool transition graph and check production decisions against an independent model. It MUST distinguish decision coverage, generated route witnesses, and real client recovery.

#### Scenario: Unseen interaction
- **WHEN** a reachable transition disagrees with production
- **THEN** the verifier reports a reproducible witness and fails the gate

### Requirement: Preserve fresh native history after a silent session
A session-only timeout fence MUST retire the socket without declaring an unrelated unanchored native transcript lost. A fresh, independently validated native history with a completed exchange or compaction and no outstanding stored tools MUST remain usable on its owner. A poisoned or abandoned anchor, incomplete history or unresolved tool manifest MUST NOT gain a new replay path. Exact settlement of a stored tool batch MUST remain provable when subsequent complete client turns follow.

#### Scenario: Session times out during a new generation
- **WHEN** two eventless timeouts fence a bridge and Codex resends self-contained compacted history that does not extend the stored prefix
- **THEN** the bridge can submit the new history once on a fresh socket without injecting the old response id

#### Scenario: Unsettled tools
- **WHEN** the stored turn still has unresolved calls or a resend omits the required output
- **THEN** the timeout alone cannot authorize unanchored recovery

### Requirement: Uncommitted native refusals keep their reset
The native Codex HTTP route MUST keep a silent stream eligible for an HTTP quota response through the first configured heartbeat interval, bounded by the existing request budget. The first upstream frame MUST end this additional wait. Accepted work MUST NOT be retried to obtain quota headers.

#### Scenario: Slow quota check before creation
- **WHEN** quota exhaustion arrives after ordinary startup probing but before the first heartbeat or upstream response
- **THEN** the native client receives a 429 with the measured reset and no duplicate dispatch

### Requirement: Native originator metadata is portable
A nonblank Codex client originator string MUST survive native replay. It MUST NOT grant replay authorization or relax validation of other metadata.

#### Scenario: A Codex update adds the client label
- **WHEN** a verified transcript includes a client originator and receives a quota refusal before acceptance
- **THEN** the original client label does not prevent an eligible handoff or hide a measured pooled reset

### Requirement: Diagnose rejected native handoffs without exposing history
A rejected native projection MUST distinguish invalid client metadata and unsupported tool declarations from unproven history using fixed labels. It MUST NOT include raw keys, values or tool arguments.

#### Scenario: Client metadata changes
- **WHEN** the same completed tool exchange includes an unknown client metadata field
- **THEN** recovery refuses the handoff and emits only the fixed metadata reason and scalar proof facts
