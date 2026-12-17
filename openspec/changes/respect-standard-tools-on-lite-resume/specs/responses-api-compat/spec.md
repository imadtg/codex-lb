## ADDED Requirements

### Requirement: Standard tool catalogs on resumed Lite history
An explicit nonempty standard tool catalog SHALL override historical Lite bundles and stale Lite markers when selecting transport mode and enforcing model support. The proxy SHALL retain the bundle and its instructions in the input.

#### Scenario: Catalog fallback on resume
- **GIVEN** a full resend with a historical Lite bundle and current web search tools
- **WHEN** the proxy forwards it over HTTP or WebSocket
- **THEN** no Lite signal or Lite reasoning override is applied
- **AND** only an exact redundant leading copy of the original ID-bearing developer text may be removed on an unanchored resend

#### Scenario: Catalog recovery
- **GIVEN** a client returns to a bundle without a top-level catalog
- **WHEN** the proxy forwards its next full request
- **THEN** it uses the ordinary Lite signal again
