# Verifying one pooled account

The [Responses contract](../openspec/specs/responses-api-compat/spec.md) defines the behavior. The lab asks whether a request can proceed safely, when a blocked request can resume, and whether the conversation survives. A passing selector alone cannot answer all three.

## Run the checks

Use a trusted local checkout with the development dependencies installed. Each driver creates disposable databases, homes and synthetic accounts. The stock check runs a packaged T3 server on loopback, starts Codex through T3 and shuts down the process group it started. It never points at an operator's T3 home. Set absolute paths for `LAB_SERVER` (standalone T3 binary), `LAB_CODEX` (a binary named codex), `LAB_T3` (trusted T3 source root), `LAB_BUN` and `LAB_EFFECT` (Effect package directory).

```sh
uv run --frozen python -m scripts.verify_continuity --out /tmp/continuity-report --provider /path/to/fresh-probe.json
```

Use a new output directory per run. The summary fails on missing client prerequisites, failed commands, missed coverage or outdated evidence. A shallow clone without the historical commits cannot establish the historical checks. The provider argument checks a saved record offline. The runner never contacts OpenAI for a new sample. For a new holdout, choose a different `--first` before inspecting any failures. The ordinary pytest suite runs the finite graph, property checks and six generated route samples. Only the explicit full command runs every gate.

The full run starts with the packaged clients. Read `clients.json` for the T3 outcome before the remaining checks finish. Each completed turn must retain exactly one final synthetic answer on the right run. A refused turn must own the only error and expose a usable recovery deadline. For timed recovery the next run must finish with its own answer. The full `summary.json` keeps the independent provider, transport and safety results. A failed or incomplete check blocks a pass even if the answers look correct.

For a single layer, run one command at a time.

```sh
uv run --frozen python -m scripts.audit_stress --controls --first 670000 --output /tmp/stress.json
uv run --frozen python -m scripts.audit_conversation --output /tmp/conversations.json
uv run --frozen python -m scripts.audit_virtual_account --mutate --ref 373cf9d26 --ref '39c50e508^' --seeds 300 --length 128 --output /tmp/pool.json
uv run --frozen python -m scripts.challenge_handoffs --ref 'b30c11cae^' --output /tmp/challenges.json
uv run --frozen python -m scripts.virtual_lifecycle --output /tmp/lifecycles.json
uv run --frozen python -m scripts.virtual_routes --cover --output /tmp/routes.json
uv run --frozen python -m scripts.virtual_routes --first 15 --count 1 --output /tmp/replay.json
uv run --frozen python -m scripts.verify_continuity --pool-only --out /tmp/pool-report
uv run --frozen python -m scripts.verify_continuity --stock-only --out /tmp/stock-report
uv run --frozen python -m scripts.verify_continuity --stock-only --turn-reset --out /tmp/launcher-report
```

Use `--pool-only` to repeat the two transfers and three exhaustion orders. Use `--stock-only` for the broader client suite including late refusals, disconnects, scheduled recovery and restarts. The last command runs the packaged T3 server with the [optional reset launcher](continuity-lab.md#optional-t3-reset-lookup-without-the-startup-wait) on its private PATH. Its report labels the run and prefixes the checks with `launcher:`. Only the T3 cases use the adapter. The full gate always runs the stock client.

## Fast decision and stream checks

The [stress runner](../scripts/audit_stress.py) starts an isolated Python process with synthetic state. By default 512 seeds drive 1,024 uncached selections each. Vary `--first` to sample new sequences. To replay a reported seed and zero-based step, set `--first` to that seed, `--seeds 1` and `--length` to the step plus one. The deterministic matrices run even on a single-seed replay.

- The [sequence generator](../scripts/stress_decisions.py) updates one to eight members. It preferentially exhausts the last selected member and combines the resulting spare capacity with a generated history and ownership constraints. A successful handoff carries the checked transcript into subsequent attempts. The report separates selections (dispatch, stop or quota), attempted moves and continued histories. The same step can contribute to several counts.
- The fixed replay matrix crosses transport, web action, tool settlement and client metadata. A separate rejection check protects compaction when the reasoning digest also matches.
- The [stream generator](../scripts/stress_streams.py) feeds real conversion and serialization functions after HTTP commitment. It crosses progress, error source, response identity, classification, deadline evidence and client contract. Unsubscribed passthrough controls check untouched provider failures. A stream witness contains the axis values. A core witness indexes the replay matrix.
- With `--controls`, the candidate must exercise all three selection outcomes and continue across an account change. The same fixed matrices then run against six local historical builds. Only the expected failures count. A missing snapshot, incomplete matrix or execution failure cannot pass. Change the random seed to challenge long histories independently of those fixed controls.

These counts measure calls to production code. They cannot be converted to years of normal use. The test supplies a verified prefix and simulated provider events. Persistence, actual dispatch, network timing, reset authorization and client behavior need separate checks. Retire a handwritten check only after preserving its assertions at the same boundary and showing that the generator detects the same faults.

## What each result establishes

- **Selector.** The [reference model](../scripts/virtual_account.py) has no application imports. It advances time until one usable member has cleared both windows. Unknown usage and local cooldowns cannot establish a subscription deadline. A credential warning remains usable until expiration. It accepts any available member, independent of ranking. The [adapter](../scripts/check_virtual_account.py) checks the production round-robin selector after every action. A provider update replaces that member's snapshot. The production selector handles time expiry. The adapter translates a warning that expires during a quota block into the single status field the selector accepts.
- **Exhaustive domain.** Two ordered members each have six credential states, eight reachable primary/secondary measurement combinations and two cooldown states. Each of the 9,216 reachable states has 30 labeled transitions including time, observation, refresh and repeated updates. Breadth-first traversal checks each edge from a reconstructed source. Longer traces retain mutable production state across operations on one to eight members. A mismatch records a shortest graph witness or a reduced seeded trace. Hypothesis also adds arbitrary disabled accounts to pools. These bounds exclude unmodeled database races, account ranking, file ownership and key policy.
- **Public route.** The [generator](../scripts/virtual_routes.py) chooses a history, stale anchors, failure position, spare credential, account reset order, old or fresh conversation and repeated text or image inputs. The 120-cell matrix covers five terminal faults, six credentials, two conversation scopes and two first retry inputs. A case reaches a cell even if a later assertion fails. The report retains incomplete traces and missing cells. The test makes real ASGI requests, writes a synthetic usage refresh, checks observed dispatches against the model, reconstructs anchored histories from an account-specific ledger, and advances past the first reset. Only message and web-search item IDs may differ. Distinct reply receipts expose duplicates. This exercise targets the native HTTP route with bridge and direct upstream paths. It samples histories and thread interleavings. Keep the [other transport and ownership tests](continuity-lab.md).
- **Owner admission.** A second matrix crosses unchanged and rewritten histories, warm and closed sockets, two owner reset orders, four peer states and thread versus established turn identity. For all 64 owner-loss combinations the independent pool model predicts the deadline. Eight healthy-owner controls check exact cache reuse and input trimming. The bridge must also avoid dispatch after exhaustion or loss of evidence, and preserve the entire history on a safe move. Subscription errors use the structured HTTP 429 body. A window header alone does not authorize a resume.
- **Challenges.** Use the same driver before and after each isolated mutation. A failed baseline, changed mutation site or broken build cannot count as detection. Historical versions are known-broken controls. They were selected with hindsight and do not estimate the probability of detecting a future bug.
- **Clients.** The stock tests use real Codex, a temporary T3 database and a buffered loopback relay. They check a refusal before acceptance, a refusal after visible text and a timed continuation. The `stock-owner` case rewrites the earlier synthetic prompt at the relay while refreshing both accounts as exhausted. It requires one HTTP 429, no upstream retry of that prompt and a deadline in T3. The scheduling case enables automatic resume only inside its disposable home. The [mobile check](../scripts/check_t3_recovery.ts) feeds the persisted failure to the T3 card with stubbed native views and command dispatch. It does not test a phone or its network. A missing reset fails even when optional launcher tests pass.
- **Provider drift.** Refresh the evidence before a release when older than seven days or after changing the client or model. Only the following explicit command sends synthetic prompts. Use the three disposable Free credential pairs described in the [lab guide](continuity-lab.md). Model discovery runs before inference. Rotate `--source` between 0, 1 and 2. The report stores codes and scores only. Missing controls, authorization errors, quota, stale reports and provider failures cannot certify a match. Recheck a mismatch before attributing it to provider drift.

```sh
uv run --frozen python -m scripts.audit_provider --confirm-free-accounts --client-version 0.179.0 --source 1 --report /tmp/probe.json
uv run --frozen python -m scripts.audit_provider --client-version 0.179.0 --report /tmp/probe.json
```

## Lifecycle schedules

The [lifecycle generator](../scripts/virtual_lifecycle.py) enumerates event orderings at selected synchronization points. A timeout bounds a stuck test. It never proves that a particular race occurred. The full verifier requires this sweep and the separate packaged-client checks. Run the standalone lifecycle command above to investigate storage, stream isolation and quota handling without installing T3.

- **Storage.** Cancel a background batch before writing or before acknowledgement, or allow it to finish. Insert a successor claim at every position or omit it. Independently vary whether a prefix has already been written and whether another event remains queued for that operation. Exercise both storage formats. A second operation shares the queue. Check the settlement decision, reject stale finalization and reconstruct both histories through fresh SQLite connections.
- **Overlapping streams.** Move the peer completion through every gap in a disconnect, return and completion sequence. Interrupt the header write or disconnect after creation or text on each HTTP route. The new request reuses the session identity. The fake provider sends the old terminal late. Check the delivered identities and deltas, exact dispatch count and reservation cleanup.
- **Refusals.** Cross generic native, Codex native and `/v1` callers with pool size, error shape, measured or missing deadline, and which side of HTTP commitment receives the last refusal. Direct HTTP checks wait for a real heartbeat on generic streams. Native streams can send headers without a heartbeat. A separate bridge matrix holds the final refusal until it observes the second request commit. It checks both reset orders, missing evidence, single-account and message-only failures under both response contracts. No test expects an already committed HTTP status to change.
- **Fault detection.** In isolated tests, discard a cancellation signal, truncate a recovered transcript or mislabel a response. Each challenge requires its own clean control and its designated assertion. Missing, repeated, skipped and broken cases cannot satisfy the gate.

The lifecycle command also checks individual boundaries.

- [Transaction visibility](../tests/integration/test_transaction_boundaries.py) pauses a SQLite writer after flush and after commit, reads from an independent connection and starts a successor claim. It checks that the old owner can no longer append. A separate matrix releases an empty or occupied session, with and without a replacement owner.
- [Provider reads](../tests/unit/test_stream_boundaries.py) inject EOF, a connection reset or task cancellation before and after each frame of a synthetic text response. The verifier checks the delivered prefix and pending tasks. A virtual clock crosses the first heartbeat and the creation and text deadlines. This layer observes the startup reader. The overlapping stream tests exercise the ASGI routes.
- [History](../tests/unit/test_continuity_boundaries.py) compares the ordered request at each of nine successive relocations. It also challenges prefix identity, truncates exchanges, changes local tool declarations and varies search history and metadata. The metadata cases place valid and malformed provenance at the start or end of a 3-, 69- or 81-item prefix and in the next turn. Each continuation adds two items. Transport labels select production decisions. No sockets open in this layer.
- **Payload size.** Vary inline audio, file data and multi-byte tool output across historical, recent and final items with and without an anchor. Check the byte thresholds, original input and retained tail. A new oversized recording can still be rejected.
- **Selection evidence.** Cross per-request exclusions and local quarantine on two simultaneous requests with opposite account order. Replay a real bridge rejection against a synthetic two-account pool, swapping which account opens first. A one-second change in the delivered reset must be detected.

The stock verifier additionally runs four account transfers through the packaged T3 server and Codex. It independently varies restarting the server between turns and closing the client connection before dispatch of the second turn. The first account refuses that turn. The second must receive the previous answer and the follow-up exactly once. T3 must persist both completed runs and both final answers. Give each synthetic answer a distinct item ID across turns. Reusing an ID can overwrite the earlier reply while both runs still report success. All provider responses are synthetic.

The three-account cases check the user-visible outcome through stock Codex and T3. When two providers refuse and the third can serve the turn, both runs must complete with no failure recorded in T3. When all three refuse, each provider takes a turn having the earliest reset. The proxy must return the earliest reset to the second. T3 can use that instant directly. When Codex reports only the hour and minute, T3 schedules the start of the following minute to avoid resuming early. The mobile card check uses that stored failure to verify the resume action and the timestamp it schedules. An action can still schedule the wrong time, so compare the stored deadline against the pool independently. The separate provider checks catch duplicate attempts, omitted history and a transfer to the wrong account even if T3 reports success.

The JSON report uses pytest case names and flags incomplete groups under `coverage/`. To replay one schedule, select its exact node in an isolated environment. For example, with a disposable SQLite URL exported as both `CODEX_LB_TEST_DATABASE_URL` and `CODEX_LB_DATABASE_URL`:

```sh
uv run --frozen python -m pytest 'tests/integration/test_virtual_writes.py::test_write_schedule[chunks_v2-2-claim-cancel]'
```

The packaged-client matrix crosses silence, response creation and visible text with immediate and committed failures, with and without a disposable server restart between turns. It observes proxy ASGI delivery before the relay buffers the response. A further scheduled test restarts T3 after the failure and checks that the saved deadline still triggers exactly one continuation. A `wire_reset_mismatch` means the proxy terminal lacked the measured deadline or changed it. A `missing_reset` means the persisted T3 failure lacks a usable deadline after transport checks.

These checks cover cooperative cancellation, fresh connections and orderly server restarts. They cannot establish behavior under power loss, arbitrary task scheduling, a physical phone disconnect or a live provider change.

## December 18 verification

The production code came from `fd5d4cb0b`. Only the lab, its tests and documentation changed. These are local measurements.

- [Selector report](evidence/virtual-account-2026-12-18.json). Every edge passed plus 300 retained-state sequences of 128 operations. All nine mutations produced a counterexample. The unmodified model exposed missing exhaustion on `373cf9d26` and a forbidden dispatch and missing exhaustion on `c6af70745`. One minimal witness expires one credential and spends the other.
- [Bridge challenges](evidence/handoff-challenges-2026-12-18.json). Each of the five generated quota handoffs worked with the current code. Removing a search action lost history, removing a tool result left no terminal event and removing a compaction caused a 502. The earlier `0e68a7c5e` lost the terminal event on web handoff. Each defect was detected through the native HTTP route.
- [Packaged clients](evidence/stock-recovery-2026-12-18.json). Codex 0.178.0 and T3 0.1.17 nightly 20261218.6431 recorded an early refusal with a usable reset. T3 dispatched one continuation at or after the deadline and it completed. A refusal 650 ms after visible text produced a usage error without a reset. The mobile card from source snapshot `958c26f0` offered no action. The full client gate therefore fails. An independent 150 ms Codex-only check also missed its snapshot once under concurrent test load and passed in isolation. The timing boundary is sensitive to scheduling.
- [First Free pair](evidence/provider-drift-2026-12-18.json) and [second Free pair](evidence/provider-drift-2026-12-18-second.json). Each recovered the synthetic tool receipt and compacted code across accounts on gpt-6-luna. Orphan tool output and corrupted compaction were rejected. The empty control never recovered the marker. This small sample says nothing about all models or production incidence. It did not exhaust a real account or test private reasoning.
- [Generated route sweep](evidence/virtual-routes-2026-12-18.json). Every first retry combination ran. All 60 fresh conversations passed. Reusing the conversation passed 44 of 60. Seven requests returned a two-hour deadline despite a one-hour measured opening. Eight touched a measured exhausted account, four of those before a successful handoff. Seed 27 reconstructed an extra assistant receipt after a Lite conversation, stale anchors, visible failure, image requests and a return to the bridge. The duplicate was in the upstream context. This does not establish a duplicate external action. Reproduce with seeds 15, 7, 31 and 27 respectively. A trace stops at its first mismatch. These counts describe generated inputs and do not measure live failure rates.

## December 20 verification

All results here are from isolated tests of local changes based on `fd5d4cb0b`. The running service still used the previous build when these incidents occurred.

- [Joint exploration](evidence/conversation-2026-12-20.json) visited 57,600 states and 771,840 transitions. It checked 172,800 distinct production decisions across HTTP streaming, the bridge and WebSocket. Those checks use the actual selection and relocation functions. They do not open 172,800 connections. A second model compares the real quarantine registry after each step of all 7,776 five-event sequences over silence, poison, healthy completion and three clock advances. All 14 seeded defects were detected, including a one-second expiry error, a dropped inline image and a substituted model.
- The [first sample](evidence/virtual-routes-fixed-2026-12-18.json) went from 104 to 120 passing generated histories after fixing stale usage, pooled deadlines and duplicate output. In the new sample beginning at 10000, seed 10172 exposed tool settlement followed by additional complete turns. Seeds 10131 and 10155 stopped at web-search exhaustion on an earlier build. They passed on retry after changing the startup probe. The earlier result did not capture the first failure precisely enough to establish its cause. The runner now saves the initial exchange before scoring it. The [complete rerun](evidence/virtual-routes-2026-12-20.json) passed all 120 generated cases and all 26 mandatory witnesses together.
- The route check requires 15 paths from the joint model, eight socket versus anchor controls and three owner recovery cases. For the timeout paths it injects failure records into the real session registry between requests. This exercises the recovery path without simulating an actual network outage. The long pair uses 420 stored items plus three new items. It models the observed counts and an updated Codex label. Unknown owner data still blocks dispatch. These are synthetic histories, not a recording of any operator conversation.
- The stock gate now also requires single-account exhaustion and multi-account handoff through the selected Codex binary. The full gate compares the provider evidence version against that binary. December 18 provider observations are historical controls for 0.178.0 and cannot qualify 0.179.0. The probes default to the repository Codex version snapshot. Supply the matching `--client-version` explicitly when testing another release.
- [Stock client results](evidence/stock-recovery-2026-12-20.json). Codex 0.179.0 and T3 0.1.18 nightly 20261220.6517 passed early refusal, a silent five-second refusal and a scheduled continuation. The handoff survived an injected stale response after switching. The after-text case failed. The terminal stream carried the exact reset, the persisted failure lacked it and the simulated mobile card could not schedule recovery. Setup timeouts were retried separately. A missing deadline still fails the full gate.
- The [client patch](../scripts/patches/codex-0.178.0-terminal-reset.patch) is an independent experiment for Codex 0.178.0. It preserves the typed deadline when parsing a terminal stream failure. All 245 codex-api unit tests passed in a disposable workspace narrowed to codex-api to avoid fetching unrelated Chromium dependencies. This verifies the library only. No patched Codex application or T3 installation was used. The proxy does not install or invoke it. No real subscription was exhausted in these tests.
- [Free-account mismatch](evidence/provider-drift-2026-12-20-mismatch.json) and [recheck](evidence/provider-drift-2026-12-20-recheck.json) used gpt-6-luna and the 0.179.0 client version header. The receiving account failed to repeat a receipt after a further exchange once. The immediate receipt and compacted code were correct both times. The updated probe now asks the same follow-up on the original account as a control. [First matched pair](evidence/provider-drift-2026-12-20.json) and [second matched pair](evidence/provider-drift-2026-12-20-second.json) recovered the receipt in both arms and passed all ten controls per run. The first two records predate the extra control and cannot satisfy the updated check. These synthetic requests measure provider behavior separately from installed Codex.
- The [bridge challenges](evidence/handoff-challenges-2026-12-20.json) detected removal of tool results, web actions and compaction. The historical build also failed as expected.

### December 20 follow-up on owner admission

A changed prefix can stop a handoff even when every authorized account has a measured reset. Returning an owner error in that case prevents Codex from scheduling a retry. The bridge now checks pool exhaustion independently at admission. If a peer is usable or its exhaustion is unconfirmed, the owner error remains. No request is sent on the strength of a reset alone.

The 64 owner combinations passed locally. Four targeted comparisons used the same synthetic refresh and HTTP assertions on upstream `8dcf2562b`, downstream `e9f5f4f03` and the working change based on that downstream revision. Both earlier builds missed the reset after a changed prefix and a closed socket. With a warm socket, upstream sent to the exhausted owner and downstream returned an owner error. Only upstream reused the exhausted owner when verified history could move to a ready spare. All three builds blocked a changed prefix with a ready spare. These checks isolate application behavior using the same test dependencies.

The lab used Codex 0.179.0 and T3 nightly 0.1.18-nightly.20261220.6533 with source `5ee2fad260e5`. A real client received a reset on the rewritten turn without sending that turn to the synthetic provider. This exercises the packaged server and the mobile card logic in isolation. It cannot establish how much capacity a live pool had at an earlier instant. The separate experimental Codex patch applies cleanly to 0.179.0, but its Rust test result above covers only 0.178.0.

Six of seven required client checks passed. The after-text control still failed because T3 received a usage failure without a reset. The scheduled control dispatched once.

### Integration with upstream 8dcf2562b

Upstream now handles retiring sessions and repeated completed output. The fork uses those implementations and snapshots the output signatures together with the matching response under the session lock. Bounded inline PNG, JPEG and WebP requests normally stay on the bridge. The image bypass checks explicitly exercise the supported rollback setting as well.

The 64 owner-loss combinations are joined by eight healthy-owner controls. They cross both identity forms and all four peer states on a matching warm session. The provider must receive exactly one request, on the original account, anchored to the prior response with only the new user message.

Before removing the single-purpose completed-output test, we ran it and the generated healthy-owner case against the same three deliberate faults at the bridge boundary. Both passed without faults. Both failed when trimming returned the original suffix, when the follow-up was replaced, and when submission substituted a different response ID. This establishes coverage for that test only. The route gate still calls three handwritten witnesses directly. The separate lifecycle gate now exercises cancelled writes across ownership changes.


### December 21 test overlap

The cancellation comparison used four handwritten cases and seven generated schedules with clean controls. Both caught ignored cancellation and cancellation loss following a claim. Only the generated schedules checked for a truncated replay. Only the handwritten test caught cancellation loss when the extracted batch left its operation queue empty.

Adding an independent queued-tail choice doubled those seven schedules to fourteen. The same four deliberate faults now all trigger generated assertions. The lifecycle gate runs all 88 write schedules. A different random route seed cannot explore a missing queue state. This experiment covers one test family and gives no guarantee of equivalence elsewhere.

### December 21 comparison across 98 families

The [fixed sample](evidence/continuity-overlap-2026-12-21.json) records fault locations on `9731f9b8c` and the detections for each handwritten test family. Most faults reverse a branch the first time a particular outcome occurs. Others deliberately change behavior, such as dropping a previous assistant message. Count a detection only when the unmodified case passed, the fault ran and an assertion or explicit generated check failed. Exclude timeouts and unrelated exceptions.

The rerun reproduced every handwritten detection and all 57 prior harness detections. Adding the boundary checks brought the combined total to 127 of 192. The harness matched every sampled detection for 54 families, some for 13 and none for 31. Of the 65 misses, 20 ran without a failed check and 45 were unobserved. Keep the handwritten checks. For 23 of the 54 complete matches the sample contained only one fault.

The 436 lifecycle cases and four packaged transfers passed with synthetic responses. Removing the prior answer during bridge submission made the packaged retry test fail. A separate 300 seeds beginning at 910000 passed 2,700 handoffs with intact code. These counts measure a selected sample of failure modes and give no estimate of the live failure rate.

### December 21 recovery checks

The next [comparison](evidence/continuity-overlap-2026-12-21.json) kept the same production snapshot and fault IDs. The additional checks exercise cold bridge recovery, persistent records, retry decisions and account ownership. The combined checks caught 163 of 192 faults, including the previous 127. They matched the handwritten detections in full for 72 families, in part for 12 and missed 14. Of those 72 matches, 28 had only one sampled fault. Twenty injections were unobserved, eight ran without a failed check and one produced an unrelated exception. Keep the handwritten checks.

The mutation experiment selects trials using branches exercised by passing controls. It excludes failures already present without injection. It predates the fixes below and the expanded four-account and bridge walks. The fourth site field marks changes relative to upstream `8dcf2562b` for guard injections. For a guard ID, an odd ID challenges a true outcome and an even ID challenges a false outcome. Named challenges instead describe a specific behavioral change.

The [route checks](../tests/integration/test_recovery_routes.py) vary the position of the first available account and the first reset across one through four accounts. They exercise native and `/v1` requests. For each eligible member the last blocking window must clear before dispatch. The first such member determines the pool deadline. Once output is visible, an earlier reset does not authorize replay.

The [selector checks](../tests/unit/test_recovery_decisions.py) cover one through four ordered members. A member can be paused or have one of 16 pairs of window deadlines from zero to three hours. The selector runs at four successive hours on retained state. This gives 88,740 ordered pools and 354,960 comparisons. Credential changes, unmeasured usage, traffic races and sticky routing fall outside this bounded enumeration and have separate tests.

The new cases exposed three issues in unmodified code. Forced HTTP could forget quota evidence after projecting search history. Direct WebSocket and a verified bridge follow-up could stop after the second refusal. Extra retries require a distinct subscription refusal before acceptance, a portable turn, the original time budget and fewer than 64 attempts. The bridge rebinds the same durable operation under the new owner before sending. Tests check the stored operation and provider account at each submission, the transcript sent to each replacement and the final reservation outcomes.

The 614-case lifecycle run passed before the final bridge expansion. Focused reruns then checked the changed bridge, ordered selection and stopping conditions. Together the runs cover the 660 current case names, including 510 results carried forward from the earlier run. This is local evidence with a simulated provider. The packaged clients and fixed mutation sample were exercised against the earlier snapshot.

### Using historical workloads

The [anonymous profile](evidence/continuity-shapes-2026-12-21.json) contains counts only. From December 17–21 the available journal had 2,588 payload decisions and 352 selections. The latter showed 9 one-candidate, 103 two-candidate and 240 four-candidate selections. Candidate count alone cannot establish which accounts could have served a request. The available records lacked per-candidate measurements and correlated terminal events.

Run the profile against the local projection function in disposable state. Replace the input file with the output of `uv run --frozen python -m scripts.continuity_shapes < journal.txt` to use a new text log.

```sh
(
  state=$(mktemp -d) || exit 1
  export CODEX_LB_DATA_DIR="$state" CODEX_LB_ENCRYPTION_KEY_FILE="$state/key"
  export CODEX_LB_DATABASE_URL="sqlite+aiosqlite:///$state/store.db"
  export CODEX_LB_TEST_DATABASE_URL="$CODEX_LB_DATABASE_URL"
  uv run --frozen python -m scripts.replay_shapes < docs/evidence/continuity-shapes-2026-12-21.json
)
```

The first replay covered 1,351 distinct prefix and suffix lengths, up to 908 items. Each synthetic history was accepted intact and its counterpart with a missing tool result was refused. Only lengths were replayed. The offline snapshot contained 119,167 request rows including deleted records from March 27 through December 20. Of 3,105 recent bridge operations, 3,078 referenced a parent. For 2,646 a unique complete immediate parent was available within the same account and session. No anchored chain reached a root under that strict check. Missing records, incomplete transcripts and legitimate account or session changes limit reconstruction. No historical error rate can be inferred from these counts.

On a loaded host, 100,000 selector comparisons took 13.53 seconds. The mixed account and history run used 128 seeds from 2751011 with 1,024 steps per seed. It took 56.10 seconds and found no violations. The four packaged transfers with simulated provider responses took 35–82 seconds each. A model step, a public request and a packaged client run exercise different layers. For repeated testing, explore distinct legal transitions first, then take representative sequences through storage, transport and clients. Preserve explicit unsafe controls even when they are absent from the profile.

### Rechecking the 29 misses

All 29 faults that escaped the previous comparison triggered assertions on the unchanged pre-fix build after expanding the checks. The [recheck](evidence/continuity-recheck-2026-12-21.json) links each fault to its passing control and detecting test. The handwritten checks needed 26 controls and the expanded checks needed 24. Exceptions, failed controls and timeouts received no credit. The frozen build lacks the new telemetry, so the small-pool trials retained the route assertions and omitted the telemetry assertions.

The original misses included 20 branches the sample never exercised, eight injections that failed to trigger an assertion and one exception. The checks now vary pool size from one to four, the form and timing of an error, the source of the transcript, tool batch size and ordering, caller scope, interrupted writes and reconnect cleanup. Testing the unique completed branch caught a fault missed with a pending tool. Observing the actual HTTP response exposed an empty or interrupted reply previously hidden by the test transport raising an exception.

Together with the previous 163 detections, this covers the 192 sampled faults across 98 handwritten families. Only the misses were rerun. The exercise used the known faults to choose cases, and 41 families have just one sampled fault. A match on a guard does not prove that every original assertion, timing or failure mode is covered. Keep the original tests until independent changes and fresh challenges demonstrate equivalent protection.

### Replaying quota incidents

With INFO logging enabled, the proxy records a bounded decision sequence for Responses turns with selection or refusal evidence. It skips simple successes and suppresses sensitive selections. Each account label is a small integer local to one turn. Version 3 records exclusions within the authorized scope, the post-filter pool, measured primary and secondary blocking windows, constraints, selections, pre-acceptance refusals and the terminal outcome. If selection checks the authorized pool separately after an owner restriction or temporary exclusion, the record includes that measurement too. Recording adds no account lookups. It contains no prompt, tool output, account ID, key or stable correlation label. Treat timing and pool size as operational data. The maximum is 128 candidate rows across all snapshots and 136 events. An overflow is marked partial.

Check an exported log or follow new incidents without access to the store or provider credentials.

```sh
uv run --frozen python -m scripts.replay_quota < journal.txt
journalctl --user -u dev.mise.codex-lb.service -o cat -f -g 'continuity_quota version=[23] ' |
  uv run --frozen python -m scripts.replay_quota --follow
```

Read the result in two steps.

1. Separate ordinary completions and other errors (`completed` and `non_quota`) from actual quota responses. Neither establishes a correct reset. A fixed list of error codes identifies common failure classes. Unrecognized values become `unclassified`.
2. For a quota response, compare the delivered deadline with the earliest measured opening. Each member must clear both blocking windows. A provider refusal supplies its own deadline. A restricted selection needs an independent observation of the authorized pool. Missing windows, incomplete sequences and ambiguous exclusions stay `inconclusive`. An apparently available spare is a lead to investigate.

An exclusion marked `request` came from the caller's retry list. The verifier identifies a prior subscription refusal on the same account when it saw one. Otherwise the list alone does not establish why the caller added it. Local quarantine, account limits and other capacity filters have separate labels. A credential warning alone does not prove loss of access. The verifier accepts version 2 records but cannot recover old exclusion reasons or distinguish expired credentials from warnings retrospectively.

Follow mode emits a verdict and any diagnostic labels per record. The summary counts each label at most once per turn, so label counts can overlap. It shows up to 20 suspect cases by input line. Exit 1 means a measured deadline mismatch or reselection of a refused account. Exit 2 means missing or inconclusive evidence, including possible unused capacity, in the absence of a confirmed violation. Exit 0 requires a verified deadline or completed handoff and no unresolved checks. HTTP observes the final application send. A WebSocket terminal can be observed before delivery. Neither proves what a client displayed.
