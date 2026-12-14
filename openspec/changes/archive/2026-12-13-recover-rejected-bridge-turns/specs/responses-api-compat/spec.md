## ADDED Requirements

### Requirement: Recover a rejected proxy-generated reference on its owner

After a first rejection of a proxy-injected reference before acceptance or visible output, the bridge SHALL allow a single same-owner unanchored replay only with complete validated history, matching reference evidence and an exclusive durable operation fence. This recovery MUST NOT replay a superseded turn, override a client reference or cross a pending request.

#### Scenario: Tool history survives a rejected proxy reference

- **WHEN** the confirmed owner rejects the injected reference after a verified prefix was trimmed and the complete resend includes paired tools
- **THEN** the bridge retries the full effective history once without that reference on the same owner

#### Scenario: An intervening completion invalidates a replay

- **WHEN** the operation advances the injected reference to a newer completed turn
- **THEN** the bridge refuses anchorless fallback based on the old prefix

### Requirement: Replace a retiring bridge before dispatch

A confirmed local retirement before submit SHALL permit at most one same-account replacement and MUST surface an explicit failure when that replacement is refused before dispatch.

#### Scenario: Replacement is also retiring

- **WHEN** both connections retire before the turn can be submitted
- **THEN** the native route returns a structured 502 without sending the turn
