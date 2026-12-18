## ADDED Requirements

### Requirement: Omit only verified empty search markers on native replay

A verified native resend SHALL omit completed web records with no action field and only validated bookkeeping. It SHALL preserve validated public actions and visible findings without injecting instructions. An omitted search MUST NOT establish proof of a completed answer or settle a pending tool.

#### Scenario: A completed search record lacks the optional action

- **WHEN** a verified native full resend contains a completed web record without the action field, a separate completed answer and a follow-up
- **THEN** the replacement receives the visible history without the empty record or a search reminder

#### Scenario: A search cannot be safely omitted

- **WHEN** the record includes an explicit null action, malformed fields, an unfinished status or an account-bound reference
- **THEN** native and generic replay MUST NOT hide that state by omitting the record
