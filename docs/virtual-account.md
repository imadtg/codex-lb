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

Use `--pool-only` to repeat two transfers and nine scheduled recoveries. These use real clock time. Use `--stock-only` for the broader client suite including late refusals, disconnects, scheduled recovery and restarts. The last command runs the packaged T3 server with the [optional reset launcher](continuity-lab.md#optional-t3-reset-lookup-without-the-startup-wait) on its private PATH. Its report labels the run and prefixes the checks with `launcher:`. Only the T3 cases use the adapter. The full gate always runs the stock client.

## Compare a generated conversation with stock T3

Choose a starting seed before reviewing results. This command needs only the absolute `LAB_CODEX` and `LAB_SERVER` paths. Use a new output directory.

```sh
uv run --frozen python -m scripts.verify_continuity --paired 3 --first 12 --out /tmp/paired-12
```

The full run includes the pair at `--first` and a second pair so every run exercises immediate transfer and timed recovery. The second pool size is drawn from the [recorded pool sizes](evidence/continuity-shapes-2026-12-21.json) within the supported range of two to four members. The driver takes the first matching schedule in the campaign before seeing its outcome. Use `--paired N` for N consecutive seeds without the other gates. To reproduce one schedule, set `--paired 1` and its seed.

Each seed launches the packaged server and Codex twice in separate homes. The synthetic provider gives the control a single account with the earliest usable opening of the pool. Both clients use the real proxy. A control failure blocks a pass and leaves attribution to pooling inconclusive.

The [generator](../scripts/virtual_lifecycle.py) varies the number of earlier turns, a local plan update, a dropped connection before dispatch, restart before sending or while waiting, an optional developer update and the order of quota openings. Members are numbered by first dispatch so equally eligible choices can differ. A replacement must retain the exact synthetic conversation. An original owner can use its own response anchor. The loopback provider resolves that anchor against the history it actually accepted.

The [fast driver](../scripts/paired_continuity.py) calls production selection, failover and relocation in virtual time. It assumes a restart restores the saved messages and a dropped connection gets retried. The packaged client has to demonstrate both. T3's stored answer and action count, the client submissions, receiving account and tool receipt are checked independently. Exact wire seconds matter even when Codex only exposes a minute to T3.

- `simulation.json` covers 10,000 seeded schedules and their combined-account controls. The distinct shape count keeps the actions, pool width and first usable member while ignoring exact delays. Replay a failing seed with the command above.
- `paired.json` compares the predicted, observed and required outcomes per packaged execution. Check both `disagreement` and `violations`. Two implementations can agree on a wrong outcome. A missing observation cannot pass.
- `summary.json` keeps the individual gates. Only the complete command exit status includes all required checks.

The clocks run in real time for packaged recovery. The simulated upstream refuses before accepting work. This comparison covers portable text and a local plan tool. Midstream interruption, ownership constraints, concurrent writes, arbitrary external side effects and live provider drift still need the separate checks below. The seed distribution is synthetic. The historical length and timing campaign is separate.

### Slow account refusals

An admitted public bridge can still send HTTP 429 while all accounts are silent. After its ordinary startup check, it waits at most until the first configured heartbeat or the request budget. This can delay HTTP headers for a silent provider. The first real frame returns immediately. The bridge sends a due heartbeat without waiting another interval. Once HTTP 200 has gone out, exhaustion must arrive as a terminal failure with any measured reset. See the [Responses contract](../openspec/specs/responses-api-compat/spec.md#requirement-preserve-silent-public-bridge-refusals-through-the-first-heartbeat).

A seeded journey now chooses prompt replies or places 2.5 seconds of simulated provider latency on the first member, on the last member or across all attempts. The single-account control gets the same total delay. Real route and packaged runs delay delivery of provider frames. The fast selection model only records the planned schedule. The nightly route stage also varies reply time around the startup and heartbeat deadlines using a virtual clock. A silent refusal that arrives as a streamed error before the expected heartbeat still fails the comparison, even if the deadline survived.

### Inline instructions during recovery

The [Responses contract](../openspec/specs/responses-api-compat/spec.md#requirement-preserve-ordinary-unanswered-follow-ups-across-durable-recovery) lets an ordinary full resend keep plain developer instructions before a question or between that question and a retry. The bridge checks the original positions after a completed answer and requires a matching stored prefix and an explicitly empty pending-tool list. It excludes the instructions only when checking whether an answer is present. The receiving account still gets each instruction in order. Lite tool bundles and native annotations have separate validation rules.

Seeds 235 and 1571867013 exercise both orderings in the route comparison. Check the delivered history even when both requests finish successfully. A reconnect to the same account can duplicate a prior answer if the proxy combines the old response ID with an untrimmed reply.

### Calibration on December 28

On the working tree based on `6c1832c83`, seeds 3, 12, 13 and 14 passed on the pool and on the one-account control with Codex 0.180.0 and T3 0.1.19-nightly.20261228.6924. The 10,000 schedules beginning at 12 covered 1,092 distinct shapes with no fast-driver violation. The two packaged timed recoveries tested a different account reopening first. The displayed delay depends on the second of the minute when each run starts. Seed 12 reported 23 seconds at the wire in both executions. T3 rounded to the next minute, so one run displayed 72 seconds and the other 32.

Replacing only `_codex_followup_context` with its preceding version reproduced repeated HTTP 502s on the pool for seed 12. T3 completed the single-account control, but the receiving history contained a duplicated answer. The fast driver originally missed that duplication. It now accounts for a durable input anchor without cached output signatures after a quota refusal. The revised prediction matched the captured failure and the current code passed a fresh paired run. This is calibration on a known failure.

The paired and full decision checks used the same 195 operator substitutions with seed 388611. Both detected 56, the broader decision checks alone detected 71 and neither received credit for 68. These counts include unreachable sites and exceptions among the uncredited results. The experiment concerns the fast checks only. Keep the separate coverage of credentials, account policy and nonportable requests. The shared comparison replaces repetitive per-scenario assertions for transferable history.

## One local overnight run

The [local runner](../scripts/overnight_continuity.py) needs the two absolute binary paths used by the paired command, the Python development environment and a C++20 compiler. Use a trusted checkout that stays unchanged for the run. Choose a fresh seed before looking at outcomes. Give each run a new private output directory and an executable temporary filesystem. The command below starts one foreground run. It installs no timer.

```sh
umask 077
seed=$(uv run --frozen python -c 'import secrets; print(secrets.randbits(31))')
uv run --frozen python -m scripts.overnight_continuity --first "$seed" --minutes 300 \
  --out "$HOME/.local/state/codex-lb-verification/run-$seed"
```

The initial 10,000 schedules supply candidate conversations and replayable decision environments. A small batch also exercises the native and v1 routes with a synthetic client. The [budget and coverage rules](#testing-environmental-changes-and-client-reuse) prioritize new interactions while retaining disagreement, historical and blind slots. Features include pool width, immediate or timed recovery, first usable account, follow-up order, connection loss, restart timing, local plan use and earlier turn count.

The first client comparison runs alone. Later comparisons share Python startup and collection in batches of up to four pairs. Choose `--batch-size` from 1 to 8. Each pair runs adjacent cases and alternates which role goes first. The default uses fresh T3 and Codex processes, independent proxy databases and the real clock. Accelerator options are described below.

Read `progress.json` for the current stage and the outcomes so far. The `active_seeds` list records the whole pending batch. Results are scored after pytest returns. An interrupted batch can lose up to one batch of observations. Each coverage field gives the attempted count followed by the available count in the generated batch. An attempted interaction can still have a failed or incomplete result. Use the reported seed with `--paired 1` to reproduce a comparison. Detailed observations are in `pair-SEED.json`. A pass requires a successful process exit and a finished report with every check passed. A stale running report after a crash is incomplete.

- `challenge.json` uses equal budgets of 32 conversations each, comparing consecutive seeds with the prioritized list on the same deliberate code changes. Only the fast driver is mutated. The stage checks that the comparison ran with clean baselines and detected faults in both samples. It does not require either sample to win. Inspect the site labels and survivors separately.
- `branch-trial.json` records the sampled branch challenge against the generated environments. The default sample is 16. A completed trial can have survivors.
- `workload.json` records the paced 460 million turns with injected member changes and the much smaller sample of histories checked against Python. The native and v1 route tests consume selected lengths and pool sizes in `shapes.json`. They use fresh synthetic requests and controls.
- `decisions.json` covers 512 sequences of 1,024 uncached decisions plus the stream and history matrices. The remaining budget goes to serial packaged comparisons.

The time budget controls admission of further comparisons. The runner requires 11 minutes remaining to admit a pair and 22 for a blind pair with a second accelerated execution. It allows an in-flight test to finish. Use a supervisor that owns the whole process group hierarchy for a hard wall-clock limit. A supervisor timeout cannot count as a pass. This local campaign supplements the full verification gate. It does not contact live accounts or replace provider, ownership or concurrency checks.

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
- **Clients.** The stock tests use real Codex, a temporary T3 database and a buffered loopback relay. They check a refusal before acceptance, a refusal after visible text and a timed continuation. The `stock-owner` case rewrites the earlier synthetic prompt at the relay while refreshing both accounts as exhausted. It requires one HTTP 429, no upstream retry of that prompt and a deadline in T3. Scheduling cases enable automatic resume only inside disposable homes. The [mobile check](../scripts/check_t3_recovery.ts) feeds the persisted failure to the T3 card with stubbed native views and command dispatch. It does not test a phone or its network. A missing reset fails even when optional launcher tests pass.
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

## Comparing a pool with one logical account

For the same transferable request, compare a single eligible account with a pool that has to get past one or more definitive refusals. Both must deliver the same answer or the same intrinsic error. For an exhausted pool, configure the control with the earliest measured opening. The paired HTTP test checks the native and v1 routes, the dispatched history, distinct attempts, the final answer or error, and the reset timestamp. It uses synthetic provider replies, including input errors. It does not send actual audio or images to the provider. It exercises pre-commit delivery with a generous probe timeout. The stock client and lifecycle checks cover delivery after commitment.

### Running the offline experiment

Use Python 3.13 with the development dependencies and a C++20 compiler named `c++`. The compiler writes its executable to the temporary directory. Use an executable filesystem for that directory. Only the route tests need a database. Keep both database variables isolated even in scripts importing the application.

```sh
(
  set -eu
  state=$(mktemp -d)
  export CODEX_LB_DATA_DIR="$state" CODEX_LB_ENCRYPTION_KEY_FILE="$state/key"
  export CODEX_LB_DATABASE_URL="sqlite+aiosqlite:///$state/store.db"
  export CODEX_LB_TEST_DATABASE_URL="$CODEX_LB_DATABASE_URL"
  uv run --frozen python -m scripts.audit_equivalence --turns 73050000 --samples 4096 --report "$state/stress.json"
  uv run --frozen python -m scripts.audit_equivalence --paced --seed 388611 --turns 460000000 --samples 4096 --report "$state/paced.json"
  EQUIVALENCE_PAIRS=32 uv run --frozen pytest -q tests/integration/test_logical_account.py
  echo "$state"
)
```

The [event generator](../scripts/equivalence_events.cpp) samples [observed prefix and suffix lengths](evidence/continuity-shapes-2026-12-21.json) jointly. Widths are drawn independently from the pool histogram. The generator starts a new pool every 256 requests. Up to eight sessions compete for it. A new request to a busy slot settles its pending operation first. Late failures with an old account generation cannot overwrite a newer update in this simulation. An accepted failure never starts another attempt. These are workload assumptions. Use the lifecycle and route checks to verify the actual proxy.

- Stress mode starts from a random mix of credentials, cooldowns and quota states. It injects refusals on one in twelve dispatches on average, updates a member on one in eight requests and advances a logical hour on one in 32 requests. Pending calls span one to seven arrivals.
- Paced mode starts with usable accounts and injects refusals on one in 100 dispatches on average. It samples a [joint histogram](evidence/continuity-timing-2026-12-27.json) of consecutive request log gaps, latency and session reuse from December 22–27. The first two values are seconds rounded to the nearest power of two on a log scale with a one-second minimum for positive values. The third is the position among the eight most recent distinct conversations with session ID fallback. Eight means new, missing or evicted. The 3,026 normal requests exclude warmups. Recorded gaps approximate arrivals. Resampling removes long-range correlations and does not reconstruct original sessions. The frequency of synthetic refusals is a test parameter.
- A primary or secondary quota lasts one or two logical ticks. Workload totals describe initial dispatches. A replacement lookup means capacity was available in that modeled state. It does not establish a completed handoff.

The [driver](../scripts/audit_equivalence.py) materializes the Python round-robin selector for 11 states per member and pool widths one, two and four. It independently checks which accounts can serve and when the pool opens. Repeated visits reuse that table. The Python history check uses the measured lengths with synthetic content on a regular sample plus the first occurrence of each width, overlap, owner-change and refusal combination. Replay a history witness with `history_case(*witness["original"])`. Its reduced pair of lengths is a smaller reproducer when available. The separate graph checks every one-step transition from reachable two-member states with fresh rows. The model omits scheduler behavior, arbitrary Python hooks, persistence and the provider.

For the failover function the only use of the integer candidate count is a comparison with zero. The checker inspects the source for that partition and exercises both classes with all declared failure types and boolean inputs. The argument assumes ordinary built-in values, the reviewed pure function and the declared input domain. This proves a small policy decision under those assumptions. It cannot prove that callers pass the right arguments.

The reset comparison has a second finite check. The unit test restricts the source of `UsageRefusal.earliest` to comparisons of optional deadlines, tests whether a value is absent and checks both relative orders and ties. These cases cover plain integer deadlines of any magnitude because the method cannot inspect magnitude separately. This excludes the upstream parser and the code collecting evidence.

To replay representative dimensions through ASGI, add `--route-shapes "$state/routes.json"` to a campaign, then run the following inside the same disposable environment.

```sh
EQUIVALENCE_ROUTE_SHAPES="$state/routes.json" uv run --frozen pytest -q tests/integration/test_logical_account.py
```

The pairs preserve sampled total length, pool width and whether the initial selection stopped. They use explicit pre-acceptance refusals with synthetic deadlines. They do not recreate the timeline, ownership history or the reason an original selection stopped. Pairing checks that the route can deliver a result consistent with its authorized synthetic pool. The separate session campaign changes credentials and capacity between related requests, including the next request after reset. Use the following commands to repeat its 120 coverage seeds and 300 consecutive seeds. The driver also runs fixed witnesses outside the generated sessions.

```sh
uv run --frozen python -m scripts.virtual_routes --cover --first 1228000 --output "$state/coverage.json"
uv run --frozen python -m scripts.virtual_routes --first 1229900 --count 300 --output "$state/sessions.json"
```

### Measuring the checker

The [challenge driver](../scripts/challenge_equivalence.py) substitutes one comparison or boolean operator at a time in memory. It selects sites by syntax independently of execution coverage. Always run it as a separate process with the same throwaway environment. Preserve the digest before drawing a random seed. Passing the count from the first invocation as `--count` runs the entire inventory.

```sh
uv run --frozen python -m scripts.challenge_equivalence > "$state/freeze"
read -r digest population < "$state/freeze"
seed=$(uv run --frozen python -c 'import secrets; print(secrets.randbits(63))')
uv run --frozen python -m scripts.challenge_equivalence --freeze "$digest" --seed "$seed" --count 128 --report "$state/draw.json"
uv run --frozen python -m scripts.challenge_equivalence --freeze "$digest" --seed "$seed" --count 128 --remaining --report "$state/rest.json"
```

The base suite covers basic selection, history and failover. The expanded suite adds expiry, policy, batch and context variation. The default full suite also crosses transient backoff with ownership, missing prefix evidence with history shape, and developer content with proof boundaries. It checks foreground and spare-capacity traffic separately and exercises recovery probes across supported routing strategies. Use `--suite base` or `--suite expanded` to narrow the checks. The scope excludes large parts of the proxy, client and storage layer.

To measure overlap, repeat the same draw with `--suite paired` and a new report path. Match the site labels between reports. This runs the fast driver for seeds 0 through 127 with their single-account controls. It records the first failing schedule for each detected change. Run that seed through the packaged clients separately to establish a visible consequence.

To repeat the post-extraction run, use the following command after freezing the inventory above. Check the digest against the measurements. The same seed and population size can select different operators after a refactor.

```sh
uv run --frozen python -m scripts.challenge_equivalence --freeze "$digest" --seed 1937180600060680711 --count "$population" --report "$state/full.json"
```

A detected change reached the replacement and produced an explicit contract violation after the clean controls passed. An exception, an unreached operator or a reached operator without a complaint gets no credit. A surviving mutation may be equivalent on these inputs. Treat all of these as research leads. Neither the fraction detected nor the virtual clock estimates production reliability.

### December 28 experiment

The [measurements](evidence/logical-account-2026-12-28.json) separate the historical rerun, new substitutions, workloads, route traffic and client controls. The 192 historical guard flips use the archived December 21 build and previously successful witnesses. They establish reproducibility. They influenced the harness and cannot measure generalization. The initial 193 operator substitutions use a separate inventory on the recorded production tree. Some can affect previously tested code.

The original draw of 128 exposed an instrumentation bug. Replacing a module attribute missed a direct import. The corrected run replaced both references and was repeated with the same draw. The other 65 operators stayed out of the first round of development. A subsequent diagnostic sweep changed peer health, owner restrictions, arrival time relative to backoff expiry and the structure of the prefix and developer context. It found 20 more substitutions that changed the decision on at least one input. The full suite detected these after the expansion. That last comparison is retrospective.

The stock late-refusal control uses one usable account. The stream carried the deadline, but the packaged client did not expose the resume action. The single-account control reproduces that failure. The paused Free accounts had expired before that provider preflight. The December 28 controls below use newly available accounts.

### Selector follow-up

We tested each of 39 missed selector substitutions against 814 cases on the original code. Nine changed admission or the refusal category. The stronger checks caught all nine when rerun against the same operators. Six affected recovery probes, two affected local policy denials and one stranded an ordinary selection. Twelve others changed only the preferred account, eight only changed diagnostics and ten showed no difference on these inputs. A preference can still affect later turns. This follow-up used known misses and cannot estimate detection on unseen faults.

The selector now isolates the delay and permission to retry an account in transient backoff. The permission check observes only counts of zero, one or many waiting accounts and three flags. The contract checks all 24 combinations and guards the count comparisons in the source. A separate comparison against the earlier selector found identical winners, errors, deadlines and state changes across 51,480 inputs. This sampled comparison covers all nine strategies and both traffic classes. It makes no claim about concurrent updates.

The old decision logs alone could verify three of 31 quota deadlines. Nearby usage snapshots corroborated all 31 across four distinct reset times. For each exhausted account we used its latest blocking deadline, then took the earliest across accounts. Snapshots up to five minutes old cannot establish exact eligibility at the instant of refusal.

### Reading a clean run

Use zero unexpected pooling differences as the acceptance rule. Count an intrinsic failure as shared only when the single-account control returns it too. A successful pooled response with missing history, an extra side effect or a different reset still fails. Keep unmatched outcomes in a separate queue. For the next blind trial, freeze the revision and checks before observing new incidents. Group correlated retries as one incident, establish what a single account could have done and count the first verdict before changing the checker. Report missing controls and false alarms separately. A small number of observed failures or a long quiet period cannot by itself establish 97% detection.

Do not equate elapsed simulated time with equivalent production exposure. Timing was sampled from five days, including a long idle interval. Every campaign reuses a finite decision table and synthetic provider behavior. A quiet day can advance the clock by a day without testing a new branch. Distinct decisions, client-visible outcomes and previously unseen differences measure separate things.

### Unanswered messages after reset

A quota refusal can leave multiple unanswered messages in the next full resend. A retry can also include fresh developer instructions. With a verified prefix, an empty tool manifest and a retained final answer, the proxy preserves the whole group in order. It still requires a user message at the end and checks ownership before dispatch. See the [native replay contract](../openspec/specs/responses-api-compat/spec.md#requirement-preserve-successive-unanswered-native-inputs).

The checker enumerates ordered user and developer sequences up to five items, with final answers, commentary and missing evidence. It detected the old rejection without relying on an incident's item counts. The December 28 follow-up inventory has 195 substitutions after the boundary change. The earlier 193-site comparison remains tied to its recorded candidate.

The conversation graph now distinguishes a manual or scheduled continuation after refusal from a fresh request. A single refused request can be followed by another user input, with one optional developer update before either input. The graph crosses this order with history type, ownership, capacity, transport, inline images and model switches. This finite bound excludes arbitrarily many retries. The separate sampled workload generates longer ordered sequences that fit the measured suffix, with distinct text for each position. Counts and lengths come from the profile. The roles, their placement and their frequency are synthetic.

The same short orders drive the packaged pool tests. For each order, let each of the three accounts reopen first. T3 sends the continuation in its own time. Codex builds the history. A test relay supplies the optional developer message. Compare the messages before and after refusal and check the recipient against the earliest opening. An old response ID is allowed only on the original account. Check the message contents on the wire as well as the final T3 answer. The fake provider can reply OK even to a truncated request. The timed cases use a rolling initial deadline so their minute offsets depend on the clock.

On December 28 the graph covered 156,800 states and 2,099,840 transitions. The paced campaign with seed 388611, one million turns and 4,096 regular samples checked 4,145 synthetic histories against production relocation, including 950 continuations. Of these, 102 contained updates. The sample found no violation on `6c1832c83`. Substituting only the preceding version of `_codex_followup_context` produced a refusal at turn 19,531. The reproducer reduced from 375 prefix items to one. The four new items were a completed answer, developer update, unanswered user request and continuation. The seed was already used in this guide. This measures detection of a known defect.

All nine scheduled combinations passed with Codex 0.180.0 and T3 0.1.19-nightly.20261228.6924 against the loopback provider. Each produced one scheduled dispatch, one new completed answer and the expected ordered messages. During development one concurrent run delivered the quota failure inside an HTTP 200 stream and T3 lacked the deadline. Serial success does not rule out that timing failure. These checks did not exercise a phone or a live quota reset.

### Free controls on December 28

The [synthetic results](evidence/resume-controls-2026-12-28.json) cover two disjoint pairs of Free accounts listing gpt-6-luna. The probe sent complete synthetic histories directly to the provider. It used no user conversations, real tools or forced quota exhaustion. The [probe](../scripts/probe_portable_history.py) supports `resume` alongside `relay` and `compaction`. Run the cases separately with the existing disposable credential setup. The named-value and separator trials here used independent prompts. Two interrupted batches were retried and excluded from the scores.

Both recipients recalled the tool receipt, chained receipt and compacted value. Both providers rejected orphan results and damaged compactions. One same-account compaction trial failed exact recall. In exploratory prompts even same-account answers sometimes missed requested values. With named values, both pairs omitted the middle developer value on both the same and replacement accounts while retaining both user values. On the replacement, presenting that middle value as user input recovered all three. That role change is a test control only. Changing a developer instruction into a user message changes its authority.

A separate developer instruction changed the answer separator in all four trials. Both controls without the instruction used the default. Preserve the instruction even when the model does not quote its contents. These samples test whether transfer can work. They cannot measure a production failure rate.

### Calibrating packaged client acceleration

Use the [packaged comparison contract](../openspec/specs/responses-api-compat/spec.md#scenario-compare-accelerated-packaged-clients-with-reference-execution) before opting into acceleration. On Linux, set `LAB_SERVER` and `LAB_CODEX` to absolute paths to the packaged binaries and use an absolute path to a trusted multithreaded libfaketime build. The verifier loads the library into its disposable test process and passes it to its isolated client processes. The host clock and the normal verifier are unaffected.

```sh
uv run python -m scripts.calibrate_clients --out /tmp/lb-calibration-new \
  --faketime /usr/lib/faketime/libfaketimeMT.so.1 1571867013 1571865892
```

Use a new output directory. The command runs each schedule with a single account and a pool, first using fresh homes and ordinary time, then with acceleration. A successful comparison requires the same ordered history, attempt order, recipient, tool count, turn statuses, submissions and provider reset. The client can report an exact instant or the first minute boundary after it. Both executions must use the same rule. The T3 continuation must name the failed run, be requested at or after the displayed deadline and reach the provider in order. The provider is a loopback fixture. Results cover these seeds and builds only.

With only `--faketime`, the snapshot is a SQLite backup after registering the project, before creating any thread. Each restore starts fresh T3 and Codex processes, recreates the working directory at the registered path and configures a new loopback endpoint. No conversation, tool result or provider session is reused. The verifier waits for both the provider opening and T3’s recorded recovery plan. It skips only the remaining rounding delay, leaving at least five seconds before the displayed deadline. If there is no such gap, the case runs without a clock step. Calibration requires at least one actual step across the batch. T3 still initiates the retry. Watchdogs use real monotonic time. Statically linked Codex can retain real time, and an idle interval skipped this way cannot expose every heartbeat, expiry or concurrency race.

Pass the same `--faketime` option to `scripts.overnight_continuity` for a separately labeled accelerated campaign. Keep a real-time sample for calibration, particularly after changing client versions. An accelerated campaign alone cannot establish equivalence. Unfinished checks do not count as successful comparisons.

On December 29, [three schedules](evidence/client-calibration-2026-12-29.json) matched on Codex 0.180.0 and T3 0.1.19-nightly.20261228.6939 with libfaketimeMT 0.9.14. They covered a restart while waiting with a dropped connection and tool call (1571867013), scheduled recovery with a developer update (235) and immediate failover with a tool call (1571865892). The six accelerated executions included four restores. They took 294 seconds in total against 438 seconds for the six reference executions. Clock steps accounted for 45 seconds of skipped waiting. The order of execution, minute phases and machine load varied. These data do not isolate the speedup from restoring the project.

Earlier, stepping immediately after observing the failure introduced an extra T3 runtime instruction in four out of four restarted conversations. Waiting for the recovery plan alone still produced a mismatch in one of two. The final rule also waits for the provider opening. It passed this sample. Keep the strict history check and repeat the calibration with different timings. The underlying cause of T3 repeating its instructions is unconfirmed.

### Testing environmental changes and client reuse

The [verification contract](../openspec/specs/responses-api-compat/spec.md#scenario-generated-environmental-changes) requires separate evidence for decisions, routes and actual clients. For the common conversation schedule, one oracle expects the ordered inputs, answers, tool effects, attempts, earliest reopening, recipient and submission count. Each implementation must match that expectation. Agreement between two implementations alone cannot pass. Only the packaged run observes T3’s displayed recovery time, failed-run link and actual automatic dispatch.

The [local runner](#one-local-overnight-run) distinguishes planned seeds, active work, attempted interactions and completed comparisons. In each 20 planned pairs, ten slots seek coverage, four revisit disagreements, three sample historical pool widths and three use independent cold seeds. These are slots, so actual time shares vary. Pass `--history /path/to/progress.json` to replay a previous campaign's failed and successful seeds. Recorded pool widths do not reconstruct private conversations. Empty queues fall back to coverage with an explicit label. The planner maximizes pair and triple coverage first, then new four-way combinations per estimated second. Estimates use the previous overnight median by restart and recovery mode. Blind seeds do not influence ranking. Control and pool order alternates.

The [environment generator](../scripts/continuity_world.py) creates enabled conversation transitions and independent changes to credentials, quota windows, probes, backoff, ownership, transport and provider state. Reproduce a decision witness by passing its seed, a count of one and an output path to `python -m scripts.continuity_world` in a disposable environment. The same seed supplies the portable conversation to the [route and client driver](../tests/integration/test_continuity_client.py). The policy probes, interleaved event paths and portable conversation are distinct evaluations. Only the portable subset runs across all layers. In the route driver disconnects before dispatch, serialization on restart and client scheduling are simulated. ASGI, bridge routing, history projection and database persistence use the real application. Input-only diagnostics record roles, positions and synthetic event labels. Unknown history items still fail.

In the compiled workload, `--paced --churn` gives each arrival a one-in-eight chance of replacing one member's state, even during a pending request. This is a synthetic stress rate. Keep the ordinary paced run as a baseline. The table checks selection against an independent eligibility calculation. It cannot establish that every history or race was exercised in the proxy. For the December 29 run the 460 million arrivals included 198 million stops. Most of these describe unavailable synthetic pools. This is unsuitable for estimating a user's failure rate.

### Replaying changes between turns

The [concrete environment driver](../scripts/continuity_environment.py) runs paired variations of synthetic schedules through the [request fixtures](../tests/integration/continuity_environment.py). It uses the independent account model for the expected outcome. It checks the actual reset against generated account windows, counts dispatches and compares the history received by the provider with the original request. A response can complete and still fail these checks. The separate packaged driver checks actual tool execution and T3 scheduling.

- Discovery can run after the last supported member closes its window, before it reopens. The other active plan lacks the requested model. Scheduled client pairs also vary this poll using a separate random draw. A poll must reach the other plan while the supported members are limited.
- Weekly funding, previous-response ownership, completed tools and metadata vary across one-account controls and pools of two to eight. The queue check moves a second WebSocket submission across an upstream disconnect. The burst check uses the real keepalive reader and a synthetic bounded queue.
- Compare the [fixed controls](evidence/continuity-controls.json) separately. Each record pins the upstream proposal head and names a local witness. The completed-tool witness covers a safe subset of the broad stateless replay proposal. Backup rotation and forecast sampling are operational controls. No fixed example earns discovery credit.

A five-hour campaign targets 20 minutes for decision work, 100 for proxy execution, 150 for clients and 30 for refinement. The decision suite has a fixed workload. The proxy stage uses the remaining time up to minute 120. Client admission stops before minute 270 with room for the current batch. The last stage tries smaller schedules and cold client replays. A reduction needs the original failure class on re-execution. A changed failure or an incomplete batch never counts as a pass. The service launcher provides the outer time limit.

For replay, use a disposable database and set `CONTINUITY_PLANS` to the absolute path of a saved `environment-N/plans.json`. Invoke `uv run --frozen pytest tests/integration/continuity_environment.py`. The [verification contract](../openspec/specs/responses-api-compat/spec.md#requirement-compare-concrete-environments-with-the-combined-account) distinguishes observed disagreements from missing evidence. Look in `environment.json` for the differing fields and `refinement.json` for the last confirmed reduction. Prioritize these seeds on the next run with `--history`. Environment seeds and packaged client seeds are independent schedules.

For a blind check, preserve the checkout digest, schedules, observations and mutation inventory **before** reading the next upstream report. Compare the saved symptom, triggering conditions and route against an independent reproducer. Record missing coverage or an inconclusive match separately. Reruns after editing the generator measure improvement on known defects. The [December 29 comparison](evidence/continuity-environments-2026-12-29.json) is a known-defect measurement.

### Calibration and fault challenges

```sh
uv run python -m scripts.calibrate_clients --out /tmp/reuse-new --reuse \
  --faketime /absolute/path/to/libfaketimeMT.so.1 16 1571865892 235
uv run python -m scripts.challenge_clients --out /tmp/fault-new --seed 1571865892 \
  --driver native --driver v1 --driver packaged \
  app.modules.proxy.replay_relocation.decide_relocation:115:4:branch
```

With `--reuse`, one disposable T3 server can host successive fresh threads. Each uses an isolated proxy fixture and a unique synthetic prompt marker. Cases already requiring a restart before the follow-up can branch from a stopped, completed conversation with the same tool and warmup prefix. The harness backs up the T3 database and copies only the synthetic rollout, thread index and environment identifier. It rebuilds proxy state from synthetic requests with a fresh key and remaps the new turn tokens. It checks the owner, accepted response IDs and exact synthetic prefix at every step. T3 must resume the native session, retain the completed tool action and produce the correct transcript. No active process is checkpointed. A waiting restart still starts a fresh case. The clock option remains independent. A blind accelerated comparison also needs a successful cold execution.

The night job samples branch inversions at the decision layer. The separate client challenge accepts branch labels from that inventory. It establishes a clean pair before applying each fault in an isolated process. A change to a prediction cannot earn credit for a client detection. Check the recorded reach marker and the actual output or error. Unreached branches, incomplete controls and unexplained crashes cannot count as successful detections. Labels depend on the source revision. Regenerate them after line changes.

See the [December 29 measurements](evidence/verification-world-2026-12-29.json). All 71 previously missed substitutions were detected at the decision layer. This comparison reuses known defects. Independent branch inversions still have survivors. Keep the focused regressions. Reuse and wall-clock acceleration remain opt-in. Samples are too small and machine load too variable to infer a stable throughput multiplier. The scheduled developer-update cases on the generic Responses route remain discrepancies. Keep them visible even when native Codex succeeds.
