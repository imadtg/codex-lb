## ADDED Requirements

### Requirement: Verify continuity across interrupted lifecycles
The offline verifier SHALL generate replayable schedules across concurrent streams, durable write boundaries, owner changes and client restarts. It MUST check observed transitions, isolation, exact replay and client recovery separately and fail on missing witnesses.

#### Scenario: A batch loses its acknowledgement
- **WHEN** a write is cancelled before or after storage and a successor claims the session
- **THEN** the verifier checks through a new connection that unconfirmed history cannot replay and an independent operation remains intact

#### Scenario: A client leaves while another stream is active
- **WHEN** a client disconnects during an overlapping response
- **THEN** the verifier checks delivery to the remaining client and a new request for cross-stream output and duplicate dispatches

#### Scenario: HTTP commitment precedes a refusal
- **WHEN** a measured reset reaches the proxy after HTTP commitment
- **THEN** the verifier checks the terminal stream and separately requires a usable deadline from the packaged client
