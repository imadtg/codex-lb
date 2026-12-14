## ADDED Requirements

### Requirement: Native tool replay preserves split text and trailing client context

Native replay SHALL preserve text separators in otherwise valid multipart tool results. After exact durable prefix and call validation, a complete repeated call and result MAY carry local item IDs and be followed by validated native developer context. Neither separators nor developer context SHALL count as evidence of a result. The service MUST NOT relax prefix matching or accept response-owned IDs on results for calls pending in the prefix.

#### Scenario: Tool history includes a separator and a runtime update

- **WHEN** the owner is unavailable and a verified full resend repeats the recorded call and its matching multipart result followed by native runtime context
- **THEN** the fresh dispatch retains all text segments and the update in order, without replaying item IDs

#### Scenario: Result or call evidence is incomplete

- **WHEN** the result has only blank text parts, contains unknown fields, settles a changed call, or omits a parallel result
- **THEN** this exception cannot authorize replay
