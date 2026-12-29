## ADDED Requirements

### Requirement: Preserve silent public bridge refusals through the first heartbeat

After admission a silent public Responses bridge MUST keep its first read eligible for HTTP error delivery until the first configured heartbeat or request budget, whichever comes first. The extra wait MUST stop on the first frame, MUST NOT restart for each member and MUST NOT apply to forwarded cleanup acknowledgements or disabled heartbeats.

#### Scenario: Exhaustion after ordinary startup probing
- **WHEN** all eligible members refuse before the first heartbeat and before any output
- **THEN** the client receives HTTP 429 with the earliest proven usable reset and no duplicate dispatch

#### Scenario: A heartbeat or real frame commits the stream
- **WHEN** the public bridge reaches its first heartbeat in silence or receives a response frame
- **THEN** it delivers the heartbeat or frame without another wait interval
- **AND** a subsequent refusal retains its measured reset in a single terminal failure without replaying accepted work

#### Scenario: Verification varies provider latency
- **WHEN** offline verification generates account handoffs
- **THEN** it SHALL vary the timing of provider replies separately from quota opening times and check delivery before and after commitment
