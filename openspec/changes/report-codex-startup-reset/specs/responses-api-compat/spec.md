## ADDED Requirements

### Requirement: Report an immediate Codex quota reset after response creation

When a native Codex creation is immediately followed during startup by a confirmed subscription refusal with a usable future reset, the response SHALL expose the reset to Codex without replaying the accepted request. The proxy MUST preserve the original stream lifecycle, bound the wait and leave public Responses unchanged.

#### Scenario: Created then immediately refused

- **WHEN** a confirmed usage failure arrives in the bounded startup interval after creation
- **THEN** the client gets a reset and one terminal failure for the original response.
