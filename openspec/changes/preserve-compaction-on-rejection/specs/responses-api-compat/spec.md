## ADDED Requirements

### Requirement: Preserve compaction during encrypted reasoning recovery
On the HTTP bridge only encrypted reasoning items SHALL be eligible for automatic omission on rejection or later digest matches. Compaction and compaction summary items MUST remain intact.

#### Scenario: Mixed request is rejected
- **WHEN** a pre-output ciphertext rejection qualifies for same-account recovery
- **THEN** the single retry MUST keep every summary while omitting rejected reasoning

#### Scenario: Only a summary is encrypted
- **WHEN** the provider rejects ciphertext and no reasoning item can be omitted
- **THEN** the bridge MUST propagate the rejection without retrying a shorter history
