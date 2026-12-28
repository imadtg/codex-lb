## ADDED Requirements

### Requirement: Preserve successive unanswered native inputs

With an exact stored prefix and an empty tool manifest, native recovery SHALL preserve consecutive user messages and validated developer updates after a newly retained final answer in their original order. The group MUST end in a user message. Updates MUST NOT establish completion, settlement or ownership.

#### Scenario: More input arrives after refusal
- **WHEN** a portable full resend following a final answer gains another user message, with or without intervening developer updates, before a reply is accepted
- **THEN** the replacement receives the complete sequence without the old response anchor

#### Scenario: A new message cannot repair missing evidence
- **WHEN** the history relies on plain developer updates after commentary, an unverified prefix, an unsettled call or account-bound state
- **THEN** appending more user messages cannot make the history eligible for relocation
