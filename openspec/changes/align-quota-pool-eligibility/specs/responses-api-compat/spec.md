## ADDED Requirements

### Requirement: Exhaustion follows credential eligibility across turns

When checking for pool-wide usage exhaustion, the proxy SHALL exclude paused, deactivated and credential-blocked accounts including reauthentication accounts with known expired access tokens. A reauthentication warning alone MUST NOT exclude an otherwise usable account. The proxy MUST NOT infer exhaustion from an empty eligible pool or a transient routing block.

#### Scenario: Another request follows a quota refusal

- **WHEN** every routable account has confirmed usage exhaustion and other accounts require new credentials
- **THEN** the next Responses selection preserves usage_limit_reached and the authoritative earliest reset

#### Scenario: An account can still serve

- **WHEN** a reauthentication warning leaves a valid routable access token
- **THEN** that account continues to participate in selection and exhaustion checks
