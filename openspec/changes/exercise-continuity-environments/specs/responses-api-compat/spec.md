## ADDED Requirements

### Requirement: Compare concrete environments with the combined account

The lab SHALL vary user history, client binding, account availability, discovery, concurrency and delivery order. It MUST compare visible progress, history, action multiplicity and measured deadlines wherever applicable. It MUST distinguish generated findings, known checks, incomplete evidence and client limitations.

#### Scenario: Discovery runs while capacity is closed

- **WHEN** a supported account recovers between discovery ticks
- **THEN** verification checks service on the next request without requiring a second successful catalog refresh

#### Scenario: Equal simulated outcomes differ at a real boundary

- **WHEN** two concrete schedules agree in the fast abstraction and disagree at the proxy
- **THEN** save replayable evidence of the difference and prioritize additional checks of the differing dimensions

#### Scenario: Nightly campaign is interrupted

- **WHEN** an execution layer does not complete
- **THEN** retain prior findings and never report the missing layer as passed

### Requirement: Preserve continuity and truthful failure delivery across pool changes

A fully exhausted eligible pool with verified reset evidence MUST yield the earliest usable reset even for a pinned request. A pinned request MUST NOT use an ineligible account. Complete portable history MAY move before acceptance. Unknown ownership, pending work and visible output MUST retain their safety fences.

#### Scenario: A refusal follows completed client work

- **WHEN** a forced HTTP request carrying a self-contained sequence of validated local calls and matching outputs is refused for quota before acceptance
- **THEN** retry on a distinct eligible account with the same input including local identifiers, tool namespaces, compaction and results
- **AND** refuse transfer when an output is missing, ownership is unresolved, or any work may already have been accepted

#### Scenario: Weekly funding leaves no dispatch candidates

- **WHEN** weekly routing filters out all members of an unrestricted pool with confirmed exhaustion
- **THEN** use the earliest proven reset across eligible members without making an unfunded account selectable

#### Scenario: Usage refresh identifies an unavailable credential

- **WHEN** the usage endpoint returns a recognized permanent credential error
- **THEN** persist its canonical reason and invalidate routing for deactivated accounts and reauthentication reasons that block service

#### Scenario: Concurrent delivery and recovery

- **WHEN** a connection ends before acknowledgement with another turn waiting
- **THEN** handle the first turn before admitting its successor and settle each reservation once
- **AND** a frameless drop alone does not penalize the account

#### Scenario: Failure or buffered delivery

- **WHEN** a local handoff is refused before dispatch
- **THEN** return the HTTP refusal before committing the stream
- **AND** public terminal failure envelopes preserve the known model

#### Scenario: Timely stream consumer

- **WHEN** a provider flushes many small frames
- **THEN** an immediately consuming reader can drain the burst in order and retain bounded buffering

### Requirement: Native WebSocket replay precedes a queued response.create

For a direct Responses WebSocket, when an upstream reader completes with a
pre-`response.created` replay while a newer request is waiting for
response-create admission, the proxy MUST cancel or finish the losing admission
wait, retain exactly one already-prepared newer request, and dispatch the replay
before resuming admission for that newer request. The proxy MUST reuse the
prepared request and its reservation without starting a second heartbeat or
dispatching the queued request twice.

#### Scenario: A clean close does not time out the queued turn

- **GIVEN** turn A owns response-create admission and the client queues turn B
- **WHEN** the upstream closes cleanly before A emits `response.created`
- **THEN** A is replayed first on the replacement upstream
- **AND** B keeps its existing reservation and heartbeat during the replay
- **AND** once the upstream acknowledges A with `response.created`, B can be
  admitted and sent without waiting for A's `response.completed`
- **AND** B does not receive `response_create_gate_timeout`

#### Scenario: WebSocket cancellation settles the deferred request

- **GIVEN** turn B holds an API-key reservation while A is replayed
- **WHEN** the WebSocket session is cancelled while B is deferred or waiting
  for admission to resume
- **THEN** the proxy cancels and awaits any pending admission task
- **AND** it clears the deferred slot, stops B's heartbeat and releases B's
  reservation and any gate it holds exactly once
- **AND** B is never sent upstream

### Requirement: Upstream WebSocket close codes are logged

When the upstream WebSocket serving a streamed Responses request closes before a terminal response event, the proxy MUST log the request id and the close code. It MUST NOT log the close reason.

#### Scenario: socket closes before the response finishes

- **GIVEN** a streamed Responses request is using an upstream WebSocket
- **WHEN** the socket closes with code 1011 before a terminal response event
- **THEN** one warning records the request id and `close_code=1011`

### Requirement: Explicit continuations preserve client visualization state

When trimming replay before the first tool output on an explicit `previous_response_id` follow-up, the WebSocket and HTTP bridge paths MUST retain the adjacent `untrusted_input` function call if that output is a `function_call_output` with the same `visualization_state_`-prefixed `call_id`.

#### Scenario: A new visualization follows replayed items

- **WHEN** an otherwise trimmable prefix ends with a matching visualization call immediately before its output
- **THEN** the proxy trims the earlier replay and forwards the call, output, and remaining input in order with the same `previous_response_id`

#### Scenario: An ordinary call or mismatched output does not qualify

- **WHEN** the call name, ID prefix, output type, or ID match is absent
- **THEN** the proxy applies the existing replay rules without extending the retained input

### Requirement: Required continuity owners preserve proven pool exhaustion

Before dispatch, a Responses request pinned to a continuity owner SHALL report
`usage_limit_reached` only when the owner itself and the full eligible pool
have known usage exhaustion. Selection MUST keep the owner constraint for
routing while checking quota across the request's eligible accounts.

#### Scenario: Required owner and pool exhausted

- **WHEN** both the required owner and every eligible alternative are exhausted by known usage windows
- **THEN** HTTP Responses returns 429 with `error.code` and `error.type` set to `usage_limit_reached`
- **AND** a WebSocket connect failure carries the same usage-limit error
- **AND** the failure includes the pool's earliest authoritative `resets_at` when known
- **AND** the proxy does not wait for local capacity or dispatch on another account
- **AND** an unexhausted short window does not contribute a reset time

#### Scenario: Weekly funding filters out the required owner

- **WHEN** weekly-first selection removes the owner and every eligible account has confirmed usage exhaustion
- **THEN** the proxy reports the usage limit even with an existing hard session mapping
- **AND** the mapping stays unchanged and no unfunded account is admitted
- **AND** a full short window counts even if the account has weekly quota or purchased credits
- **AND** a weekly sample in the primary slot never counts as a separate short window
- **AND** a window that has reset by selection time contributes neither exhaustion nor a reset time
- **AND** missing weekly evidence cannot establish pool exhaustion
- **AND** a long window covered by usable credits contributes neither exhaustion nor a reset, even during cooldown

#### Scenario: An existing WebSocket rechecks a pinned turn

- **WHEN** owner revalidation on a reused socket proves pool exhaustion before dispatch
- **THEN** the turn receives a `response.failed` event with error type and code `usage_limit_reached`
- **AND** the error carries the authoritative reset when known and the turn is not sent upstream

#### Scenario: A pending owner-bound turn loses its connection before output

- **WHEN** reconnect proves pool exhaustion for the turn being replayed
- **THEN** its terminal error retains the usage-limit code, type and any authoritative reset
- **AND** cleanup does not reuse the turn's quota result for other pending requests

#### Scenario: Continuity is the only constraint preventing service

- **WHEN** the required owner is exhausted and an eligible peer still has quota
- **THEN** the existing owner recovery and retirement rules apply
- **AND** the proxy does not report pool exhaustion or transfer an explicit anchor to the peer

#### Scenario: Owner unavailable without usage evidence

- **WHEN** the owner is missing, paused, requires reauthentication or cannot be looked up
- **THEN** exhaustion of other accounts does not turn the owner failure into a usage-limit error
- **AND** local limits and accepted replay ownership keep their existing contracts

### Requirement: Oversize inline images bypass the bridge to upstream HTTP

With `CODEX_LB_HTTP_RESPONSES_SESSION_BRIDGE_INLINE_IMAGES_ENABLED` enabled
(default `true`), a `/v1/responses` or `/backend-api/codex/responses` request
carrying only strict base64 JPEG/PNG/WebP `input_image` URLs where at least one
decodes above 5,000,000 bytes SHALL bypass the HTTP responses bridge and force
upstream HTTP (`"http"`) instead of returning HTTP 400 `payload_too_large`.
Bounded images (`<= 5,000,000` bytes) and explicit `false` rollback are
unchanged.

#### Scenario: Oversize inline image in current turn forces upstream HTTP

- **GIVEN** the HTTP responses bridge and inline-image admission are enabled
- **AND** `http_downstream_transport_policy` is `"always_websocket"`
- **WHEN** a `/v1/responses` or `/backend-api/codex/responses` request carries an inline JPEG/PNG/WebP `input_image` decoding to 5,000,001 or 5,623,872 bytes (or an encoded segment longer than 6,666,668 characters) within the stock WebSocket payload budget
- **THEN** the request bypasses the HTTP responses bridge without opening a bridge connection
- **AND** upstream HTTP transport (`"http"`) is forced instead of returning HTTP 400 `payload_too_large`
- **AND** `http_bridge_routing{stage="bypass",reason="image"}` is recorded
- **AND** no account exclusion or error-health penalty occurs

#### Scenario: Oversize inline image nested in tool output or replayed history bypasses cleanly

- **GIVEN** the HTTP responses bridge and inline-image admission are enabled
- **WHEN** a request carries a shape-valid inline `input_image` decoding above 5,000,000 bytes nested in a `function_call_output` or `custom_tool_call_output`, or in replayed history before an assistant turn and a follow-up `continue` message
- **THEN** the request bypasses the bridge and forces upstream HTTP transport instead of failing with HTTP 400 `payload_too_large`

#### Scenario: Oversize inline image with payload over stock WebSocket budget logs payload_size

- **GIVEN** the HTTP responses bridge and inline-image admission are enabled
- **WHEN** a request carries a shape-valid inline `input_image` decoding above 5,000,000 bytes and its serialized payload estimate exceeds the stock WebSocket payload budget
- **THEN** the request bypasses the bridge and forces upstream HTTP transport
- **AND** `http_bridge_routing{stage="bypass",reason="payload_size"}` is recorded

#### Scenario: Subsequent text turn still uses the HTTP bridge

- **GIVEN** an earlier request bypassed the bridge due to an oversize inline image
- **WHEN** a follow-up request carries only text (or inline images at most 5,000,000 decoded bytes)
- **THEN** the follow-up request is admitted onto the HTTP responses bridge normally

#### Scenario: Exact 5,000,000-byte boundary stays bridged

- **GIVEN** the HTTP responses bridge and inline-image admission are enabled
- **WHEN** a request carries only inline JPEG/PNG/WebP images decoding to at most 5,000,000 bytes inclusive (within the 64 MiB frame cap)
- **THEN** the request remains admitted onto the HTTP responses bridge

### Requirement: Public Responses failure envelopes carry model metadata
Public Responses failure envelopes with a missing model MUST include the known effective request model, or the model already observed for that response. They MUST NOT replace a reported upstream model, change the terminal error to success, or initiate a replay.

#### Scenario: Truncated public stream before response creation provides model metadata
- **GIVEN** an effective request model is known
- **WHEN** the public stream ends before a response envelope or a contract violation is observed, without forwarding unparseable SSE data
- **THEN** the synthetic created and failed response events MUST include that model
- **AND** the failed event MUST retain the truncation error

#### Scenario: Existing response model takes precedence
- **GIVEN** upstream supplies a non-empty model in an original response envelope, regardless of event type
- **WHEN** a public failure envelope is normalized
- **THEN** the reported model MUST be preserved
- **AND** a later synthetic failure MUST use the observed model if its own model is absent

#### Scenario: Unparseable source data is passed through
- **GIVEN** a public source-routed stream forwards unparseable SSE data
- **WHEN** the stream ends without an interpretable terminal event
- **THEN** the normalizer MUST NOT synthesize a terminal failure solely because the stream ended

#### Scenario: Native Codex failure is unaffected
- **GIVEN** the public Responses compatibility contract is disabled
- **WHEN** a native stream fails
- **THEN** the native failure event MUST NOT gain public-only model metadata

## MODIFIED Requirements

### Requirement: Upstream websocket drops penalize affected accounts

When an upstream websocket closes while one or more streamed response requests
are pending and have not reached a terminal event, the proxy MUST record a
transient upstream error for the account before signaling failure for those
pending requests, except when the close carries a classified process-wide
network failure or upstream WebSocket liveness timeout, is a clean close
(`close_code = 1000`) before any `response.*` event, carries the classified
per-socket `upstream_keepalive_timeout` transport error, or is a terminal HTTP
bridge or direct Responses WebSocket close/error for which the adapter positively reports that no
upstream-authored close frame was observed (`close_code` is absent, the
adapter-synthesized RFC 6455 code `1006`, or an adapter-synthesized normal
closure code on EOF). Clean pre-response closes,
keepalive timeouts, process-wide network failures, and liveness timeouts MUST
remain account-neutral and use their classified error and bounded retry or
retry-circuit handling. A frame-less terminal HTTP bridge or direct
Responses WebSocket ending MUST remain account-neutral regardless of response-event count or buffered model-output
progress. Unless the zero-event transport recovery succeeds, it MUST still fail
the interrupted request as `stream_incomplete`. For an error-kind
message, the proxy MUST require positive adapter provenance that the transport
ended; for close-kind messages with an absent close code, it MUST require
positive adapter provenance that no close frame was received. Protocol errors
or upstream-authored empty close frames without that provenance MUST retain
their existing account-health treatment. It MUST NOT make a post-output request
eligible for transparent redispatch, and an operation with response events or
buffered model output MUST remain acknowledged in the durable ledger. HTTP bridge
transport replay MUST NOT follow any response event, including lifecycle-only
progress; independent accepted capacity-terminal retry remains governed by its own rules. Only a
frame-less drop with zero response events and no buffered model output MAY
contribute to the existing windowed eventless account drain signal; a
post-output drop MUST NOT contribute to that signal.

For other closes, the proxy MUST surface `stream_incomplete` to affected pending
requests except when a direct Responses WebSocket request has already
successfully emitted a finite integer `sequence_number`. For that sequenced
direct-WebSocket case, the proxy MUST record the request outcome as
`stream_incomplete` without emitting a synthetic terminal frame under the active
response id, then MUST close the downstream WebSocket with code 1011, unless the
request satisfies the verified no-generation prewarm recovery contract defined in
"Direct WebSocket replay never mixes numeric response sequences" and its one-shot
replay succeeds.

#### Scenario: websocket closes before pending responses complete
- **GIVEN** a streamed response request is pending on an upstream websocket
- **AND** the direct downstream response has not emitted a numeric sequence, or the request uses another transport
- **WHEN** the websocket closes before a terminal response event is observed
- **AND** the close is neither a classified account-neutral failure nor a frame-less terminal HTTP bridge or direct WebSocket ending
- **THEN** the pending request fails with `stream_incomplete`
- **AND** the account receives a transient upstream failure signal for routing

#### Scenario: frame-less HTTP bridge drop after output remains account-neutral

- **GIVEN** an HTTP bridge request has emitted model or tool output or buffered a reasoning prelude
- **WHEN** its adapter reports a close-kind ending with no received close frame or an error-kind transport ending
- **AND** no upstream-authored close frame was received
- **THEN** the request fails once with `stream_incomplete`
- **AND** the upstream request is not transparently redispatched
- **AND** the account receives no error-health write or eventless account signal

#### Scenario: frame-less direct WebSocket drop after output remains account-neutral

- **GIVEN** a direct `/v1/responses` or `/backend-api/codex/responses` WebSocket request has received output
- **WHEN** its adapter reports a transport ending with no upstream-authored close frame
- **THEN** the request fails once with `stream_incomplete`
- **AND** the upstream request is not transparently redispatched
- **AND** the account receives no error-health write

#### Scenario: sequenced direct websocket closes before completion
- **GIVEN** a direct Responses WebSocket request has successfully emitted a finite integer `sequence_number`
- **AND** the request does not satisfy the verified no-generation prewarm recovery contract
- **WHEN** the upstream websocket closes before a terminal response event is observed
- **AND** the close does not carry a classified process-wide network failure or upstream WebSocket liveness timeout
- **AND** the ending is not frame-less
- **THEN** the request is recorded as failed with `stream_incomplete`
- **AND** no synthetic terminal frame is emitted under the active response id
- **AND** the downstream WebSocket closes with code 1011
- **AND** the account receives a transient upstream failure signal for routing

#### Scenario: websocket liveness timeout remains account neutral
- **GIVEN** a streamed response request is pending on an upstream websocket
- **WHEN** its transport reports `upstream_websocket_liveness_timeout`
- **THEN** the pending request fails with that classified error code
- **AND** the account receives no failure-health signal
- **AND** the request is not transparently replayed

#### Scenario: clean pre-response close does not penalize the account
- **GIVEN** a hard-affinity HTTP bridge request is pending with no surfaced response event
- **WHEN** the upstream websocket closes cleanly before response output
- **THEN** the proxy records the clean-close retry-circuit outcome
- **AND** the selected account is not penalized

#### Scenario: created-only generate-false Codex prewarm recovers
- **GIVEN** a direct Responses WebSocket request is classified by Codex turn
  metadata as `request_kind = "prewarm"`
- **AND** its normalized request body contains `generate = false`
- **AND** only `response.created` at numeric sequence `0` has been sent
  downstream, with no other response progress or visible output
- **WHEN** the upstream websocket closes before the terminal event
- **THEN** the proxy MAY perform the existing bounded one-shot replay
- **AND** it suppresses the replayed `response.created`
- **AND** it forwards only replay numeric sequences that advance beyond `0`
- **AND** the recovered request is finalized and logged exactly once
