## ADDED Requirements

### Requirement: Retain the successful Codex owner across HTTP bridge bypass

A completed native raw response with a newly synthesized turn token SHALL bind the token to the successful account within the API key and thread. A matching bridge continuation MUST respect this owner. A failed request, another thread or another API key MUST NOT grant ownership.

#### Scenario: Tool result follows a screenshot

- **WHEN** an inline image went over the raw path and the client echoes the issued token with the tool result
- **THEN** the bridge dispatches once to the account that completed the image request.
