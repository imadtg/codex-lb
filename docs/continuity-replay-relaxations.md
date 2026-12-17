# How much context survives a handoff?

## December 17, 2026

Keep visible messages and completed tool results. Preserve accepted encrypted reasoning, but assume a replacement account may have to rethink. The [current contract](../openspec/specs/responses-api-compat/spec.md) still requires a verified prefix and matching tool results. Private reasoning cannot prove that a tool ran.

With Codex client version 0.178.0, three Free accounts advertised both tested models. The [paired experiment](../scripts/probe_paired_continuations.py) repeats each of six ordered account pairs in four shuffled blocks. A source must reply READY with an encrypted reasoning item. Each eligible history has two independent same-account continuations, a cross-account continuation, and two cross-account controls that strip IDs or omit reasoning. Comparison uses the first same-account continuation as a reference. It measures repeatability, not the unknown original choice.

| Model | Eligible starts | Same account | Different account | Strip IDs | Omit reasoning |
|---|---|---|---|---|---|
| gpt-5.6-luna | 23/24 | 17/23 | 4/23 | 3/23 | 5/23 |
| gpt-6-luna | 24/24 | 22/24 | 5/23 | 4/24 | 1/21 |

The last four columns count matches among strictly parseable pairs. Every cross-account match was 42, including the controls. To check for this common-answer bias, a separate trial used a private 16-character code once per ordered pair and model. The two same-account replies agreed on 11 of 12 starts. Neither cross-account arm produced a valid code on any start. There are zero comparable cross-account code pairs. This small sample cannot establish a server change since September or identify whether the provider discarded, ignored or could not use the reasoning.

The [aggregate](evidence/paired-luna-2026-12-17.json) uses b for the second same-account reply, cross for intact history, strip for removed IDs and omit for removed reasoning. The original September result used a different sample and client.

### Fresh portable history tests

The [December history results](evidence/portable-history-2026-12-17.json) supplement the paired reasoning runs. Three Free accounts advertised both Luna models. Only synthetic data was sent directly to the provider. These are small repeated samples on a shared set of accounts. They establish observed behavior, not independence or a permanent backend guarantee.

| Evidence | What we observed | Recovery decision |
|---|---|---|
| Encrypted compaction | The recipient saw a random 20-hex-character code only inside the summary. Exact recall was 8/8 on the original account and 8/8 across accounts, 7/8 after stripping IDs. All four corrupt controls failed verification and all four empty controls missed. | Preserve summary ciphertext. A rejected request can drop reasoning once. Surface a persistent failure instead of silently erasing the summary. |
| Encrypted collaboration | A synthetic reserved mailbox declaration produced an encrypted message. No tool was executed. We copied that message into an agent delivery. The alternate recovered the code in 3/3 trials, twice exactly. Original accounts recovered it in 2/3. No empty control recovered it. All corrupted deliveries were rejected. | Preserve validated deliveries verbatim. The September answer also appeared in the instructions. The new prompt never exposed the code outside the delivery. |
| Local tool results | Both models rejected a direct HTTP owner delta using previous_response_id. Both returned the random receipt with a complete call and result on each account and again after relaying the owner's answer. Orphan controls failed. | Require matched calls and results. A delta on an existing WebSocket has a different contract. |
| Long histories | Both models recovered receipts 0, 31 and 63 from 64 synthetic calls on both accounts. Removing pair 31 lost that receipt. | Preserve order and results. This samples three positions and does not test the provider context ceiling. |
| Deferred search | On 5.6 both cross-account trials recovered the marker and omission lost it. On 6 even the original account missed the exact marker in both trials. | Retain completed search items. A failed positive control cannot establish loss in transit. |
| Web search | One 5.6 source, 12 continuations per arm, no new tools. The owner produced 12 distinct texts. The alternate produced five in 11 completions, three in 11 when search was omitted. Two network errors. | Accepting search history does not prove recall. A changing headline and unconstrained text make this a weak semantic test. |

The first four compaction trials included corruption and empty controls. Four further trials varied receipt wording and shuffled the three positive arms. One ID-stripped continuation missed. This sample cannot isolate whether item IDs affected recall. Counts for the relay use complete matched chains. Earlier interrupted trials included an owner answer that did not match exactly. The old nonexistent-model control was excluded from live traffic to avoid intentionally spending requests on unsupported models. Explicit catalog exclusions belong in local routing tests.

To repeat an arm with the same three disposable accounts, follow the environment and safety steps below. The delivery probe obtains the current built-in collaboration schema from [a synthetic loopback Codex session](../scripts/probe_catalog_resume.py). It never executes generated operations. See the [continuity lab](continuity-lab.md) for offline checks.

```sh
uv run --frozen python -m scripts.probe_portable_history compaction --model gpt-6-luna --confirm-free-accounts
```

Choose `delivery`, `relay` or `long` for the other histories. The [original search probe](../scripts/probe_cross_account_context_portability.py) supplies the search variants. Avoid inferring semantics from text hashes alone.

### Reproduction

The live probe spends quota. Use three distinct disposable Free accounts only. Supply FREE_0_ACCOUNT_ID and FREE_0_TOKEN through FREE_2_ACCOUNT_ID and FREE_2_TOKEN in the environment. Confirm the plan separately. The script checks each model catalog before inference, bypasses the proxy, refuses to overwrite output and stores only eligibility and agreement flags. Run from the root with disposable app state as in AGENTS.md.

```sh
uv run --frozen python -m scripts.probe_paired_continuations --confirm-free-accounts --output numbers.jsonl
uv run --frozen python -m scripts.probe_paired_continuations --confirm-free-accounts --code --output codes.jsonl
```

## Historical notes from the September and October fork

The remaining notes describe the [pre-rebuild implementation](https://github.com/imadtg/codex-lb/tree/8b56314d0). See [downstream verification](downstream-verification.md) for current checks.

This page records places where this fork admits a cross-account Codex replay
that published codex-lb `v1.25.0-beta.8` (`bb4db9d0`) rejects. These are narrow
protocol allowances, not a presumption that arbitrary retained state is
portable. Each allowance keeps its own shape checks and negative controls.

The detailed beta.8 comparison and source ledger remain in
[`openspec/changes/archive/2026-09-13-integrate-beta8-continuity/test-evidence.md`](https://github.com/imadtg/codex-lb/blob/8b56314d0/openspec/changes/archive/2026-09-13-integrate-beta8-continuity/test-evidence.md).

| Local allowance | Boundary | Evidence level |
|---|---|---|
| Exact settled direct-tool batches can establish a complete resend, including bounded commentary and later turns | Every persisted call must have one matching terminal output; order, prefix fingerprint, and pending-call manifest must agree | Disposable public-process provider scenarios plus incident logs |
| Fingerprinted historical developer metadata can survive projection | Only validated `turn_id` / `content_item_kinds` metadata in positions bounded by the tool lifecycle | Disposable public-process scenarios and Codex-shaped histories |
| Plaintext `agent_message` deliveries can act as fresh follow-up input | Exact author, recipient, content, and metadata shapes; they never count as retained assistant output | Incident-derived process scenarios and classifier controls |
| Codex namespace declarations and call identity can survive account handoff | Nested tools are recursively validated; provider projection remains separately closed | Codex source plus disposable public-process scenarios |
| The exact host `codex_app.automation_update` heartbeat can act as fresh input | Exact field set, heartbeat XML shape, finite timestamp, and no unsettled call | Upstream maintainer review evidence plus malformed-shape controls |
| Encrypted collaboration `agent_message` delivery can move between ChatGPT accounts | Exactly `[input_text envelope, encrypted_content]`; ciphertext is nonblank and preserved verbatim; all response-owned item IDs and the old response anchor are removed | Direct OpenAI valid/corrupt experiment, Codex source, helper tests, and an HTTP-bridge regression |
| A pre-visible permanent credential rejection releases a soft dispatch owner | Only an unanchored full resend may move; the handoff unlinks top-level source item IDs but preserves reasoning, search records, tool outputs, and nested values; previous-response, turn-state, and file owners remain strict | Read-only production trace reduction, two Free-to-Free Luna repetitions, and public-route regressions |
| Completed reasoning and search records remain in an account handoff projection | The projection removes only top-level source item IDs; reasoning ciphertext must be nonblank, search records must be completed, and explicit file/container/vector-store/MCP references still reject the replay | 100-pair same-account control versus 100-pair cross-account Luna experiment |

The first five allowances landed earlier in this fork. Commit `bdf3e5ef` adds
the encrypted collaboration allowance. This ledger should gain a row whenever
another conservative replay rejection is relaxed, including its precise proof
and rollback condition.

## Revoked credential dispatch-owner incident

On 2026-09-16, three unanchored HTTP requests selected an account whose OAuth
token OpenAI rejected as `token_revoked`. Each request carried full compacted
history with retained `reasoning`, so initial dispatch correctly established a
provisional body owner. The forced refresh then permanently disabled that
account and excluded it from the retry pool, but left the provisional owner in
place. Selection therefore required and excluded the same account and replaced
the useful auth failure with `preferred_account_unavailable`, even though other
accounts were serving the same model.

The earlier implementation applied the same replay projection used for quota
handoff when a post-401 forced refresh failed permanently. That projection
omitted reasoning and completed search records. This fork now releases only
the provisional owner and unlinks top-level source item IDs; it sends the full
parsed history, including reasoning ciphertext and completed search records,
to the replacement account. If the request has previous-response, turn-state,
file, or single-account ownership, the owner remains strict.

The route-level regression
`test_proxy_post_401_permanent_refresh_releases_lease_and_portable_history`
recreates the production sequence through `/backend-api/codex/responses`: the
first upstream account returns `token_revoked`, its forced refresh fails
permanently, and a second eligible account receives the ID-unlinked full
history and completes. The regression asserts that reasoning, tool-search,
web-search, messages, and all nested fields survive the handoff.

## Local-tool relay experiment

On 2026-09-23, a direct Luna request on account A emitted a client function
call whose simulated local result was `TOOL-RESULT-7319`. Sending only that
result with the source `previous_response_id` was rejected by the ChatGPT Codex
endpoint before inference with HTTP 400 `Unsupported parameter:
previous_response_id`. The same call plus result, embedded in a complete ID-unlinked
transcript, was accepted by account B and produced the expected continuation.

This answers the proposed relay precisely. The owner-delta form itself is not
an independently portable request on this endpoint. If A is still available,
A can receive the complete call/output transcript and produce its continuation;
that completed continuation can then also be projected to B. But that relay
cannot rescue an exhausted A, because the relay step itself requires A to
accept another model request. B can instead continue directly from the
complete call/output transcript, which succeeded in this experiment. The
redacted artifact is
[`docs/evidence/tool-output-relay-luna-2026-09-23.json`](evidence/tool-output-relay-luna-2026-09-23.json).

## Pre-inference handoff controls

On 2026-09-23, a local function-call transcript was replayed as a complete
body on two Luna accounts. The valid complete body succeeded on both accounts.
Changing only the model to a nonexistent model produced HTTP 400 before any
continuation on either account; sending the same complete body with the valid
model to account B succeeded. This is a safe pre-inference proxy for the
account refusing a request: it verifies that preserving the call and its local
output is sufficient for a healthy account to continue. It is deliberately not
claimed to reproduce quota exhaustion, which was not forced or consumed. The
redacted artifact is
[`docs/evidence/tool-handoff-model-failure-controls-luna-2026-09-23.json`](evidence/tool-handoff-model-failure-controls-luna-2026-09-23.json).

Combined with the relay experiment, the practical state machine is clear: an
owner can be probed only when the request is pre-inference safe; if it rejects,
retry the complete call/output transcript on another eligible account. A
previous-response-ID delta is not a relayable fallback, and a complete local
tool result must be retained to make the handoff possible.

## Owner-bound local-tool follow-up diagnostic

The native WebSocket preparation path now emits a content-free
`continuity_tool_output_delta version=1` event whenever a request carries a
`previous_response_id` and one or more tool-output items. It records only the
number of input items, tool calls, tool outputs, and whether a complete fresh
resend was proven safe. This distinguishes the case where a local tool has
already run but the client sent only an owner-bound output delta. The event
does not log the response ID, call IDs, arguments, or tool output.

The historical T3 provider logs were searched for this shape and for
`previous_response_owner_unavailable`/quota errors. They contain mentions from
the agent transcript and shell output, but no codex-lb runtime telemetry proving
that this exact local-tool/quota transition occurred. The new event is therefore
the marker to check if the symptom resurfaces.

## Context portability experiment

On 2026-09-22, a disposable direct-OpenAI probe ran twice between two active
Free accounts using `gpt-5.6-luna` and client version `0.156.0`. Every request
used `store: false`, omitted `previous_response_id`, and bypassed codex-lb.
The source and target IDs were hashed before the result was written.

The experiment separately tested hidden reasoning state, web-search history,
and client tool-search history. It compared same-account controls with full
cross-account history, ID-only unlinking, and individual item omission.

The stable findings were:

- Full tool-search history and ID-only unlinking recovered the exact opaque
  deferred-tool marker in both repetitions. Omitting `tool_search_call` and
  `tool_search_output` failed in both repetitions.
- Web-search continuation changed when history was moved across accounts in
  both repetitions, and omitting `web_search_call` also changed it. ID-only
  unlinking preserved the same-account answer in one run but not the other,
  showing that web results and model sampling can vary. The search record
  remains useful context and must not be dropped.
- Hidden reasoning ciphertext was accepted by the target in both repetitions;
  corrupting one character returned `invalid_encrypted_content`. The exact
  hidden-string continuation was stochastic. In a six-history run, full
  cross-account replay matched the one same-account control once. A tighter
  follow-up asked the source and target three times each for two retained
  histories: every target output matched one of the source outputs, while one
  source history itself produced two different outputs. This separates model
  sampling from ciphertext handling. It still does not prove cryptographic
  hidden-state equality, but it does prove that omission is not an equivalent
  context and gives no reason to delete the ciphertext.

The redacted machine-readable evidence is
[`docs/evidence/cross-account-context-portability-2026-09-22.json`](evidence/cross-account-context-portability-2026-09-22.json).

Because the two-run web-search result was potentially confounded by sampling,
the same protocol was repeated on 2026-09-23 with twelve continuations per
variant and with tools disabled on every continuation. The source prefix was
searched once, then the exact title was requested from: twelve same-account
controls, twelve cross-account continuations with the complete retained
history, and twelve cross-account continuations with only the
`web_search_call` removed. All 36 continuations completed. The same-account
control produced one dominant answer hash in all twelve runs. The cross-account
full-history and omitted-search variants each produced a different, stable
answer hash in all twelve runs, and those two cross-account distributions were
identical. This is strong evidence that the search record affects the
origin-account continuation but was not recovered equivalently by the target
account in this test; it is not evidence that the record should be deleted.
The redacted artifact is
[`docs/evidence/web-search-portability-luna-12x-no-tools-2026-09-23.json`](evidence/web-search-portability-luna-12x-no-tools-2026-09-23.json).
The repeated reasoning controls are recorded in
[`docs/evidence/cross-account-reasoning-repeatability-2026-09-22.json`](evidence/cross-account-reasoning-repeatability-2026-09-22.json).

To test the exact question more directly, a 100-trial Luna matrix asked the
source turn to choose a number from 1 to 100 only in hidden reasoning, then
replayed the same prefix into four independently regenerated second turns:
same-account full history, different-account full history, different-account
ID-only unlinking, and different-account reasoning omission. The source
control returned six recurring values rather than a uniform distribution, so
the paired comparison uses the source result from each trial as its baseline.

The paired association is the primary result: the full cross-account case had
Pearson correlation `-0.025`, Spearman correlation `0.040`, and mutual
information `0.077` bits. Exact agreement was `12%`; mean absolute difference
was `30.8`. Its distribution was `{1: 41, 37: 2, 42: 57}`, versus the
same-account distribution `{1: 2, 37: 1, 42: 27, 47: 10, 57: 38, 73: 22}`.
The total variation distance was `0.70` and Jensen-Shannon divergence was
`0.547` bits. ID-only unlinking and reasoning omission were similarly far from
the source distribution, with total variation distance `0.71` each.

A fair same-account control then used 100 shared prefixes and two independent
continuations on the source account. It produced Pearson correlation `0.788`
and exact agreement `91%` (means `55.04` and `54.63`). The paired
cross-account run produced Pearson correlation `0.075` and exact agreement
`13%` (means `51.20` and `23.14`). The approximately `0.713` drop is the
relevant comparison: independent sampling explains why the same-account
control is below 1.0, while cross-account continuation is close to
unassociated with it. The redacted control artifact is
[`docs/evidence/reasoning-number-same-same-luna-100.json`](evidence/reasoning-number-same-same-luna-100.json).

This is the clearest evidence so far that the target does not reliably recover
the same hidden committed number. The backend still accepted the reasoning
ciphertext in the earlier controls and rejected corrupted ciphertext, so the
safe proxy behavior is to preserve it verbatim while making no promise that
cross-account hidden-state continuity is equivalent to same-account
continuation. The reusable matrix probe is
[`scripts/probe_reasoning_number_matrix.py`](../scripts/probe_reasoning_number_matrix.py),
and its redacted aggregate is
[`docs/evidence/reasoning-number-matrix-luna-100.json`](evidence/reasoning-number-matrix-luna-100.json).
The rerunnable probe is
[`scripts/probe_cross_account_context_portability.py`](../scripts/probe_cross_account_context_portability.py).
It requires four environment variables for disposable source and target
credentials, never reads the codex-lb database, and records no raw model text,
tokens, ciphertext, or account IDs.

## Compaction portability

On 2026-09-23, a direct `store: false` Luna request supplied an ordinary study
code, sent the complete prefix through `compaction_trigger`, and returned one
opaque `compaction.encrypted_content` item (1,444 bytes in the recorded run).
The exact item was continued four ways: on the source account, on a second
account unchanged, on the second account with its top-level response `id`
removed, and on the second account after changing one ciphertext byte. The
first three completed with HTTP 200 and recovered the study code. The changed
ciphertext failed with HTTP 400 `invalid_encrypted_content`.

The redacted result is
[`docs/evidence/compaction-cross-account-luna-2026-09-23.json`](evidence/compaction-cross-account-luna-2026-09-23.json).
The earlier same-account-only control remains at
[`docs/evidence/compaction-memory-luna-2026-09-23.json`](evidence/compaction-memory-luna-2026-09-23.json).

This is the missing experiment separating the same-account control from the
cross-account workaround. It shows that the ChatGPT backend accepts and
validates this completed compaction context across the tested accounts. The
account-neutral replay gate therefore preserves a completed compaction item
and removes only its response-owned top-level `id`. The provider-portability
gate remains stricter: compaction is still rejected when the destination is a
third-party model source, because this experiment says nothing about that
provider's ability to interpret OpenAI's encrypted format. Hosted state, files,
turn state, and prior-response anchors remain account/provider-bound.

## Encrypted collaboration experiment

On 2026-09-15, a bounded request used one real encrypted collaboration delivery
minted while account A served the source response. The request was sent directly
to OpenAI on a verified-different account B, rather than through codex-lb. The
account identifiers were intentionally not retained in Git. The request used:

- `POST https://chatgpt.com/backend-api/codex/responses`;
- model `gpt-6-astra` and Codex client-version header `0.154.0`;
- `store: false`, no `previous_response_id`, no prompt-cache key, and no tools;
- the original plaintext envelope and 612-byte ciphertext, with response-owned
  top-level item IDs removed;
- a controlled instruction whose expected answer was `DECRYPTED`.

The unchanged ciphertext completed with HTTP 200 and returned the controlled
answer. A second request changed one character in the middle of the ciphertext.
That control emitted `response.created` and then `invalid_encrypted_content`.
The control matters: OpenAI did not merely ignore the opaque part. Its backend
validated or decrypted it, and accepted the unchanged source-account ciphertext
on the alternate account.

This proves portability for the tested ChatGPT account pair and backend behavior
on that date. It does not prove that every future account class, model, or backend
version will accept it. It also does not make `agent_message` portable to model
sources: the separate Codex-to-provider gate still rejects every such item.

The first probes used client version `0.152.0` and were rejected before inference
because `gpt-6-astra` required a newer Codex version. Those attempts say nothing
about ciphertext portability. The successful pair used `0.154.0`.

Relevant versions and provenance:

| Component | Version / identity |
|---|---|
| codex-lb published base | `v1.25.0-beta.8`, `bb4db9d08cc955743735678ccdb8d8bef19f7bea` |
| local implementation | `bdf3e5ef2d248dcf2f6060ec92bac50a8e28c0af` |
| Codex source inspected | `0.152.0`, `316795b3cf2a45e90d121d9f46499d4658b2645c` |
| Installed Codex CLI at experiment time | `0.153.4` |
| Successful request fingerprint | `0.154.0` |
| Requested model | `gpt-6-astra` |
| Python project environment | `3.13.12` |
| OpenAI backend | unversioned service observed 2026-09-15 |

OpenAI Codex PR [#26210](https://github.com/openai/codex/pull/26210) is supporting
protocol evidence: Responses encrypts collaboration arguments, Codex forwards
the ciphertext, and Responses decrypts it for recipient models. The local Codex
source renders an encrypted `InterAgentCommunication` as the same two-part
`agent_message` shape used by the experiment.

The committed evidence summary is
[`docs/evidence/encrypted-agent-portability-2026-09-15.json`](evidence/encrypted-agent-portability-2026-09-15.json).
It intentionally excludes access tokens, raw ciphertext, decrypted content,
full account identifiers, and production database records. Because the direct
experiment shows the ciphertext is decryptable across accounts, raw ciphertext
must be treated as sensitive rather than checked into Git.

## Rerun and rollback condition

Capture an encrypted `agent_message` from a disposable source-account thread as
a standalone JSON object. Keep that fixture outside Git with owner-only
permissions. Then run the direct valid/corrupt pair against a different account:

```sh
export CODEX_PORTABILITY_TARGET_TOKEN='…'
export CODEX_PORTABILITY_TARGET_ACCOUNT_ID='…'

uv run python scripts/probe_encrypted_agent_portability.py \
  --item /secure/path/agent-message.json \
  --source-account-id 'source-account-id' \
  --artifact /secure/path/portability-result.json
```

The script never contacts codex-lb and never reads its database. It sends two
`store:false` requests directly to OpenAI, records only hashes and terminal
classification, and fails unless the original completes with `DECRYPTED` while
the corrupted control returns `invalid_encrypted_content`. Its endpoint is fixed
to the official ChatGPT Codex Responses URL so a mistyped argument cannot send
the access token elsewhere. It also refuses an equal source and target account
unless `--allow-same-account-control` is explicitly supplied.

Re-enable the encrypted-agent rejection if a fresh cross-account valid probe
fails while a second run using the source account as the target and
`--allow-same-account-control` succeeds. Also re-evaluate the allowance if the
corrupt control completes, because that would invalidate the evidence that
OpenAI consumes the ciphertext. A model-version rejection requires updating the
request fingerprint before drawing either conclusion.

The process-level regression is
`test_stream_via_http_bridge_preserves_context_after_owner_unavailable[encrypted-agent-followup]`.
It supplies a fingerprinted prefix, exact pending-tool manifest, matching call
and output, encrypted agent delivery, and fresh user input through the HTTP
bridge. On the preceding fork commit it ends at
`owner_unavailable_replay_rejected` with `reason=missing_prior_output`; on
`bdf3e5ef` it strips the anchor and item IDs, preserves the ciphertext exactly,
excludes the unavailable account, and dispatches the fresh replay.
