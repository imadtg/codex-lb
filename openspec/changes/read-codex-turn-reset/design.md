## Decisions

Use the original thread and turn identifiers, scoped by API key and an opt-in client nonce. Return only a future reset proven by the terminal quota error. The deadline belongs to the refusal, so avoid global account snapshots. Keep a bounded process-local store with a short expiry. Honor quota hiding on both write and read. Drop ambiguous and replaced evidence.

The optional launcher passes stdin to Codex and adds the ordinary reset text to matching usage failures on stdout. T3 already interprets that text in the client's local time zone. Read only the trusted configured origin using the proxy key. Do not use a URL from a message or follow redirects. Time out rather than delay a failed turn indefinitely.

## Alternatives

Custom usage_url requires monthly dollar amounts and T3 filters the provider ID. Do not invent charges. WebSockets support quota events but Codex sent only a delta after the initial request. Keep full HTTP history for portability. No wrapped client is necessary when Codex handles the failed SSE reset itself.

## Risks

An unavailable process, replica change or expired receipt may leave a failure without a reset. The launcher is opt-in for single-instance stdio use. No user content belongs in the store.
