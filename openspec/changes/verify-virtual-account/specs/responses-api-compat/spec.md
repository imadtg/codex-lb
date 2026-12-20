## ADDED Requirements

### Requirement: Independent virtual account verification

The offline lab SHALL compare routing, exhaustion and reset deadlines with an independent account model. It MUST visit every reachable state and transition in its declared finite domain, exercise longer seeded traces, and distinguish client recovery from successful protocol delivery. It SHALL identify surviving mutations, missing coverage and provider assumptions separately.

#### Scenario: Unroutable credentials cannot affect reset

- **WHEN** disabled or unusable accounts join an otherwise exhausted measured pool
- **THEN** the lab requires the same earliest usable deadline and no dispatch

#### Scenario: Recovery is missing after acceptance

- **WHEN** the proxy preserves a quota failure but the stock client cannot schedule a retry
- **THEN** the lab reports missing recovery even when no duplicate dispatch occurred

#### Scenario: Challenge a broken build

- **WHEN** a historical or mutated build is checked
- **THEN** the lab distinguishes a reproducible behavioral mismatch from build errors or an unexercised check
