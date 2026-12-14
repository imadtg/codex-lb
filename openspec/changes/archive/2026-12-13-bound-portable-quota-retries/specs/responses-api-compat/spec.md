## ADDED Requirements

### Requirement: Retry complete raw HTTP histories on definitive quota rejection

Raw HTTP streaming SHALL allow another eligible account for a validated complete unanchored history after an explicit pre-acceptance quota rejection. It MUST preserve encrypted compaction, paired tools and message order, exclude exhausted accounts and respect the original deadline, routing restrictions and key scope. Only distinct quota exclusions may extend the ordinary attempt budget.

#### Scenario: Compacted input bypasses the bridge

- **WHEN** a complete conversation with an encrypted summary exceeds the bridge budget and the first account rejects it for quota
- **THEN** the native and public HTTP routes can send the complete history to an eligible replacement

#### Scenario: Three exhausted accounts precede a healthy fourth

- **WHEN** a portable full history receives three distinct first-event quota rejections
- **THEN** the selector may try a fourth eligible account without reusing an exhausted account

#### Scenario: No evidence of safe replay

- **WHEN** a request has an explicit owner, a file, an unresolved tool, a partial continuation, an ambiguous transport error, an accepted response or visible output
- **THEN** the extended quota retry path does not authorize another dispatch
