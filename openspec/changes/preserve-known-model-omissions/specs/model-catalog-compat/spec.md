## ADDED Requirements

### Requirement: Preserve known model omissions during incomplete discovery

For a model advertised by at least one subscription account, plan fallback MUST exclude accounts with a known current-plan catalog omitting that model. Accounts without evidence MUST retain plan fallback. Discovery-only metadata, operator aliases and existing separately metered quota exceptions MUST retain their existing rules.

#### Scenario: One catalog is missing

- **WHEN** one account advertises a model, a second omits it and a third has no catalog
- **THEN** selection and bridge reuse exclude the second account and retain ordinary plan checks for the third.
