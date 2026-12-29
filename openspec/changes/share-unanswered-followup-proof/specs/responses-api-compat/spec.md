## ADDED Requirements

### Requirement: Preserve ordinary unanswered follow-ups across durable recovery

For an unanchored non-Lite HTTP bridge resend with a fingerprint-verified prefix and a known empty pending-tool manifest, the proxy SHALL recognize plain text developer updates among unanswered user messages immediately after a retained completed `final_answer` outside the prefix. The sequence MUST end in a user message. Updates MUST contribute no evidence of completion or settlement. Replay MUST preserve the messages in order and deliver the retained answer exactly once.

#### Scenario: Instructions arrive before a request or during a refusal
- **WHEN** an eligible account can take a complete turn with an inline update before the question or between the unanswered question and a continuation
- **THEN** the receiving account sees the entire turn once, including the update in its original position

#### Scenario: Raw evidence remains necessary
- **WHEN** the update carries an ID, metadata, non-text content or unsupported fields, a hoisted instruction interrupts the suffix, the answer is commentary, the prefix differs, or the manifest is unknown or nonempty
- **THEN** this rule grants no replay permission
- **AND** existing Lite, native, client anchor, account binding and tool settlement restrictions still apply
