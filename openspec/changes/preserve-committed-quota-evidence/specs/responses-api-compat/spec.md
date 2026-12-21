## ADDED Requirements

### Requirement: Preserve quota evidence across HTTP commitment

A committed subscription Responses stream SHALL preserve a measured deadline and classify recognized usage messages consistently with startup refusals. An authorized turn receipt MUST support a refusal before response creation and reject conflicting response identities. Recovery MUST NOT retry accepted work or invent a deadline.

#### Scenario: Only the headers reached the client
- **WHEN** a subscription refusal with a valid deadline is raised after HTTP commitment but before response creation
- **THEN** the terminal event carries that deadline and a subscribed caller can retrieve it for that turn

#### Scenario: Heartbeat precedes a message-only refusal
- **WHEN** a generic client has already received a heartbeat and the final account returns an unambiguous usage refusal without a code
- **THEN** the stream reports a subscription error and retains any verified deadline
