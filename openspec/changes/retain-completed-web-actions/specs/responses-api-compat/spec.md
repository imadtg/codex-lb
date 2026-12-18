## MODIFIED Requirements

### Requirement: Completed search context survives native replay

Native bridge replay SHALL retain completed web searches with a nonblank query or nonempty list of nonblank queries, completed open_page and find_in_page actions with credential-free absolute HTTP(S) URLs and a nonblank pattern for find_in_page, and paired client tool searches with a query and local declarations in order. Unknown or malformed action fields MUST prevent native replay. Search context MUST NOT prove a completed answer, settle direct calls or carry account-bound references.

#### Scenario: A complete search precedes an answer

- **WHEN** validated search records precede a retained answer and follow-up in a verified resend
- **THEN** the replay retains the searches without response item IDs

#### Scenario: Search history is incomplete or unsafe

- **WHEN** search calls are unfinished, unpaired, mismatched or include bound state
- **THEN** the native projection declines the replay

#### Scenario: The owner exhausts quota after a web search

- **WHEN** a verified native follow-up includes a completed multi-query search, page open and page match before a final answer and the owner rejects before acceptance
- **THEN** a fresh replacement receives the actions unchanged in order without the old item IDs or response anchor

#### Scenario: A page action carries an unknown reference

- **WHEN** an action includes a file reference, a malformed URL or an incomplete match pattern
- **THEN** native replay declines the history
