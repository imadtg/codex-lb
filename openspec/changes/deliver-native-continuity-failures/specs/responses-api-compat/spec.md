## ADDED Requirements

### Requirement: Preserve early native quota and ownership failures

Native Codex HTTP streams allowed to expose quota SHALL report a confirmed future reset during bounded startup, including the first text delta. The proxy MUST preserve event order without resubmission. If a required owner refuses for quota before acceptance and relocation is unsafe, native HTTP MUST return an ownership error. SDK and direct WebSocket errors MUST remain unchanged.

#### Scenario: A reset follows the first text

- **WHEN** a subscription refusal arrives during the bounded startup prefix after creation and one text delta
- **THEN** the response includes the future reset and delivers the text once followed by the failure

#### Scenario: The failure arrives after startup

- **WHEN** streaming has already committed headers
- **THEN** the stream retains the failure and its reset without repeating accepted work or inventing a new header

#### Scenario: A search action contains an unverified reference

- **WHEN** the anchored owner refuses before acceptance and an unknown reference prevents relocation
- **THEN** the native caller receives a clear owner failure and no other account receives the history

### Requirement: Exercise concurrent and changing session state offline

The offline lab SHALL exercise overlapping conversations, reconnection and account reset with reproducible synthetic identities and SHALL report whether each transition occurred.

#### Scenario: A transition is missing

- **WHEN** a session test cannot observe the intended overlap, disconnect or reset
- **THEN** the runner does not score the case as verified

### Requirement: Keep independent quota deadlines during fresh bridge retry

When a fresh HTTP bridge turn is refused before acceptance by two distinct accounts, the bridge SHALL retain each account's own quota deadline and report the earliest known reset to the caller. Health changes MUST respect reservation settlement and MUST NOT override an unrelated replacement error.

#### Scenario: The first account becomes available sooner

- **WHEN** two accounts reject a fresh turn for quota and the first resets earlier
- **THEN** the pooled 429 names the earlier reset and a new request after that boundary can use the first account without retrying the still limited one

#### Scenario: No account ever accepted the initial turn

- **WHEN** two distinct accounts refuse a new unanchored turn before acceptance and a closing session has no prior continuity or operation evidence
- **THEN** lease release may retire its provisional owner under the same ownership fence so the next request can use the earliest recovered account
- **AND** a newer generation, existing anchor, recovery record or pending operation prevents that retirement
