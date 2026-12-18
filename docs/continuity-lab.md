# Testing conversation handoff

[Responses compatibility](../openspec/specs/responses-api-compat/spec.md) owns the replay rules. The [experiment ledger](continuity-replay-relaxations.md) distinguishes retained information from requests the provider merely accepts.

## Why keep both the transcript and the anchor?

Codex can resume with a full transcript. Keep that as the recovery source whenever the proxy can verify it. A healthy previous-response anchor still avoids uploading a long history and keeps access to owner-side state. Prompt caching is a separate optimization. We did not measure cache hit rates.

The [upstream relocation decision](https://github.com/Soju06/codex-lb/blob/bf7afb5d2c2a18d5b7277c6b237c58e6124b761f/app/modules/proxy/replay_relocation.py) already distinguishes client input from durable history and definitive rejection from ambiguous delivery. A client may send only the last tool result, a file may belong to one account, or a disconnected request may already have executed. No amount of visible text alone establishes which operation ran. Keep identity, settlement and dispatch evidence separate from the wire representation.

In the December 17 incident a usage reset was scheduled. On resume Codex reported missing model metadata. The proxy recorded both history mismatches and rejection of a Lite request containing standard tools. No original request bodies were retained. Codex 0.178.0 reproduced both ingredients on loopback. It prepended a second copy of the developer text, kept the original tool bundle and declared standard tools. The duplicate disappeared and a later bundle appeared on catalog recovery.

The active catalog controls signaling. Preserve the historical bundle. Collapse only the exact duplicated preface. On a verified native resend a completed assistant answer can be followed by validated local updates before the next user. The proof ignores those updates and the wire retains them. The generic v1 surface cannot borrow native session evidence. A changed prefix, missing manifest, commentary alone or unpaired result cannot authorize replay.

## Run offline

Use an isolated environment. The comparison creates disposable copies and binds separate databases. The optional CLI fixtures require an installed client, a trusted model catalog and no live accounts.

```sh
state=$(mktemp -d)
export CODEX_LB_DATA_DIR="$state"
export CODEX_LB_DATABASE_URL="sqlite+aiosqlite:///$state/test.db"
export CODEX_LB_TEST_DATABASE_URL="$CODEX_LB_DATABASE_URL"
export CODEX_LB_ENCRYPTION_KEY_FILE="$state/lab.key"
uv run --frozen python scripts/compare_downstream.py --lab-only --upstream upstream/main
uv run --frozen pytest tests/unit/test_continuity_*.py tests/simulation
uv run --frozen python -m scripts.probe_catalog_resume
LAB_CODEX="$(command -v codex)" uv run --frozen pytest tests/integration/test_continuity_client.py
```

For the mobile checks also export `LAB_T3` as an absolute trusted T3 source root, `LAB_BUN` as the Bun executable and `LAB_EFFECT` as the installed Effect package directory. The [checker](../scripts/check_t3_recovery.ts) executes selected source from that checkout. It was exercised with T3 source 958c26f0 and Effect 4.1.5. It uses Codex app-server notifications, the server reset functions and the actual mobile recovery card with stubbed native views, clocks and command dispatch. It checks absent, elapsed, late and known resets, scheduling and cancellation. It does not run a live scheduler, authenticate a mobile device or prove the next request will succeed.

For another proxy use the [loopback driver](continuity-driver.md). Keep the separate [incident tests](../tests/integration/test_downstream_continuity.py) for owner loss, altered prefixes, oversize history, post-acceptance failure, file pinning, API key scope, forced HTTP and direct WebSockets. The [process scenarios](../tests/fixtures/continuity_scenarios.json) cover restart, ambiguous delivery and multi-hop recovery. The virtual scheduler tests races and cleanup. The new generated history suite checks the production validator over 500 deterministic examples and shrinks failures. These layers do not substitute for each other.

## December 17 comparison

On the fork candidate all nine named and five seeded conversations passed. On upstream bf7afb5d2 only the accepted, visible and cipher sequences passed. The cipher sequence exercises anchored history. The separate [mixed and summary-only rejection tests](../tests/integration/test_http_bridge_invalid_encrypted_content.py) force the actual encrypted body through the rejection path. Passing the anchored case alone does not establish summary preservation.

These cases target known incidents. A failure means the proxy missed a specific downstream expectation. Several seeds can exercise the same underlying fault. The results cannot estimate a production failure rate.

Real Codex app-server completed the spare-account handoff and the three-turn handoff followed by a stale ID. It reported exhaustion both before and after acceptance. A single client connection drop before dispatch produced a retry and one successful upstream submission. A sustained outage can exhaust the client's retry budget. A transport error after dispatch does not by itself prove retrying is safe.

## Search handoff

A verified native resend can keep completed search actions with one query, a query list or both. It also keeps page opens and page matches with ordinary HTTP(S) URLs. The receiving account sees the recorded action without its old response item ID. This does not perform another search. A missing answer, unfinished action, extra reference or invalid page record can still block recovery.

On December 18, two Free Luna models across three accounts provided a small unanchored replay check. Without tools the recipient identified both filenames written into two queries, with or without IDs. Removing the calls lost both. For four package hashes independently checked against PyPI, the recipient recovered none from search records alone and all four when the visible answer contained the hash. A second check kept the original answer but asked for previously unreported digits. Both same-account and cross-account continuations returned unknown in all four cases.

Those checks measure replay, not warm server memory. Keep important findings in the visible answer. A continuation may need to look them up again. The bridge regression uses synthetic search, open_page and find_in_page records together and checks that the spare receives the actions in order and the answer intact.

### Does a reminder help?

The [December 18 paired probe](evidence/search-handoff-luna-2026-12-18.json) found no improvement in exact answers. The reminder exists only in the probe. Each of the following rows covers eight pairs across four versioned PyPI packages and two Luna models. The same receiving account got both versions in randomized order. The only difference within each pair was a developer message before the prior answer.

> Earlier web results may be unavailable. Repeat the lookup only if needed and permitted.

| Prior context | Silent successes | With reminder | Web calls, silent / reminder |
| --- | ---: | ---: | ---: |
| Search omitted, answer hidden | 8 | 8 | 9 / 10 |
| Public action retained, answer hidden | 8 | 8 | 8 / 9 |
| Answer already visible | 8 | 8 | 4 / 3 |
| New lookups forbidden | 8 | 8 | 0 / 0 |
| Only four digits visible, no explicit web instruction | 8 | 7 | 10 / 10 |

Success means matching the first 16 hex digits of the source archive SHA256 from PyPI JSON after trimming and lowercasing. When new lookups were forbidden it means answering UNKNOWN without calling the tool. One hinted partial answer failed exact matching. The probe retained no raw answers, so a formatting difference is possible. Three silent and two hinted visible-answer turns made redundant lookups. Reported input plus output tokens totaled 342,710 silent and 340,172 hinted. Variable web results dominate that difference. These small repeated tasks do not establish a reliable cost or accuracy benefit.

The first four rows use successful source-account web lookups with controlled edits to history on another Free account. The partial row uses synthetic history. All continuations had web search available, including the instruction-following control. This tests the receiving model directly. Separate route tests exercise proxy behavior. A setup run with tools disabled was excluded. One interrupted package/model group was repeated in full.

To reproduce, use three disposable Free credentials in the environment pairs `FREE_0_ACCOUNT_ID` and `FREE_0_TOKEN` through index 2. The [probe](../scripts/probe_search_handoff.py) checks each model catalog before inference. It sends public data to PyPI and OpenAI, consumes quota and writes only scores, counts and public labels. Run each command with a new output path.

```sh
uv run --frozen python -m scripts.probe_search_handoff --confirm-free-accounts --output searches.jsonl
uv run --frozen python -m scripts.probe_search_handoff --confirm-free-accounts --implicit --output partial.jsonl
```

## Where native resume works

Codex 0.178.0 uses the HTTP rate-limit headers for the reset window. In isolated tests a rate-limit event embedded in the stream did not restore the action. Changing the error code to induce a retry risked submitting accepted work again.

For native streams allowed to expose quota, the proxy briefly checks for a confirmed subscription failure after creation. It waits at most 400 ms or the shorter configured startup probe interval. The first text delta limits the remaining wait to 100 ms. A second delta or another substantive event stops the check. It reads at most eight blocks including creation and stops requesting more once the prefix reaches 16,384 characters. It forwards all events in order. This can delay the first visible event. Once HTTP headers are sent, later failures still reach the stream but T3 may lack a reset action.

When a search action has an unknown reference and its owner refuses the request for quota, the native bridge returns HTTP 502 with `previous_response_owner_unavailable`. It cannot safely send that history to another account. A verified search history can still move to a spare.

### Retrying with an image after quota exhaustion

A screenshot can move a follow-up from the bridge to direct HTTP. When all usable accounts have confirmed exhausted windows, the next request should receive a usage-limit response with the earliest authoritative reset. Accounts with expired or revoked credentials no longer hide that result. A warning that leaves a usable access token still participates in routing. The real-client test `turn-reset-retry` covers a late stream failure followed by an image attachment after usage refresh.

## Optional T3 reset lookup without the startup wait

The [handoff decisions](continuity-decisions.md) explain when a failed turn can move. For an accepted turn the original quota failure must reach the client once, even when it arrives after the HTTP headers.

With Codex 0.178.0, the regular ChatGPT login can answer `account/rateLimits/read` from the account backend. The custom command-auth provider cannot. Its [usage URL](https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/codex-api/src/endpoint/usage.rs) expects monthly USD spend. T3 also ignores a snapshot labeled with the custom provider ID for the main allowance. This adapter uses T3's existing reset-message parser and leaves the native account RPC unchanged. WebSockets can carry late quota events, but an isolated follow-up sent only a delta. Keep full HTTP resends when testing this path.

### Setup

Use a server containing this change, one proxy worker, native Responses over HTTP, API-key authentication and a T3 provider that starts a local Codex stdio app-server. Install the executable [launcher](../scripts/codex_turn_reset.py) on the host running T3's Codex process. It needs Python 3.10 or newer. Select it as the provider's Codex binary and set these variables in its trusted launch environment.

```sh
export LB_CODEX_BINARY="$(command -v codex)"
export LB_RESET_BASE_URL="http://127.0.0.1:2455/backend-api/codex"
export LB_RESET_KEY_FILE="$HOME/.config/codex-lb/client-api-key"
export LB_RESET_PROVIDER="codex-lb"
```

Use the same trusted native provider base URL and key file as the configured Codex provider. For a remote proxy use its HTTPS origin and native path. The launcher sends the key to the configured URL. It rejects redirects and cleartext non-loopback URLs. Point the binary at the real Codex executable to avoid recursion. Omit the base URL or return to the original Codex binary to disable the launcher. No service or client settings change on installation of the proxy alone.

### What to expect

The launcher sets a random client identifier in the provider headers. For an authenticated, visible-quota turn with valid thread and turn IDs the proxy skips the post-creation wait. It retains a confirmed reset in memory for up to 60 seconds after failure. The bounded store holds at most 2,048 active or recent turn entries. A new request for the same identity supersedes the old entry. No prompts or account credentials are stored there.

On a terminal usage error missing a reset time, the launcher reads `GET /backend-api/codex/turn-reset` with the same key and the client, thread and turn identifiers. It appends the local reset time in Codex's usual format. T3 rounds to the next minute. The time comes from that refusal and does not claim that the entire pool is unavailable. There is no global usage notification. A mismatch, hidden quota, eviction, restart or another worker can leave the error unchanged. A lookup can delay the failure notification and other stdio output during that read. The socket timeout is two seconds. Healthy turns make no extra request.

Run the client suite above with the T3 variables to exercise both immediate and delayed usage failures. The test rejects any use of the quota startup probe, requires no reset header, checks one dispatch of the failed turn and exercises schedule and cancel in T3. It uses synthetic accounts and a buffered HTTP relay, so it cannot measure production time to first token.
