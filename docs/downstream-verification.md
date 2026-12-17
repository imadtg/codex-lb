# Comparing downstream with upstream

Run this from the repository root after updating the local upstream ref and installing the locked test dependencies.

```sh
uv run --frozen --no-sync python scripts/compare_downstream.py --upstream upstream/main
```

The runner resolves the ref once and prints its commit. It compares the current working tree, including pending edits, with the archived upstream application and configuration. Both copies use the same local test files, Python environment and pytest settings. Each gets a temporary home, keys and SQLite store. The tests use synthetic requests and a simulated provider. The command performs no fetch, service restart or deployment.

Before comparing independent cases, the runner opens one disposable store with four successive processes. Upstream completes a model change, downstream resumes without the token on a replacement account, a restarted downstream refuses a duplicate after a dropped connection, and upstream continues with the returned token. The test checks the actual frames, the saved operation and the token lookup. Use `--swap-only` for this check alone. A failed phase stops the comparison.

A **pass** means the assertion held. A **gap** means the probe reproduced a specific known failure. Once a gap passes consistently, remove its conditional `xfail` so a recurrence fails CI. A **fail** means the test produced an unexpected result. Use `--verbose` to inspect both pytest reports, especially when an upstream test fails. Check for incompatible fixtures before attributing a failure to the product. A fork failure, a gap already fixed upstream, an incomplete run, or different test sets give a nonzero exit status. Upstream failing a downstream requirement is reported for review.

## When to retire a patch

Use the [Responses compatibility requirements](../openspec/specs/responses-api-compat/spec.md) to review the behavior behind the results.

- **Build compatibility** requires the [portable history checks](../openspec/specs/responses-api-compat/spec.md#requirement-portable-native-histories-survive-a-build-swap-without-a-branch-hint) in both directions. Retest with upstream in both positions before removing the fallback. A different prefix, another key, ambiguous branches and unresolved tools must never authorize recovery. Check that a failed connection cannot bypass the operation record.
- **Native context** includes completed query searches, paired client tool searches and model-switch instructions. Check the outgoing instructions as well as the input. Progress updates cannot replace a final answer.
- **Local compaction** requires a shorter summary to work after both owner conflict and owner loss. Explicit response IDs, files, orphan tool results and ordinary truncation must remain protected.
- **Quota handoff and context** require a complete resend on a different eligible account after early quota rejection. Verify encrypted reasoning, compaction, paired tools, the next anchored turn and refusal after acceptance. A provider rejecting ciphertext is a separate case. The bridge may retry once without the encrypted items it sent.
- **Transcript batching** requires paced events to accumulate until a flush. Also run the complete batcher tests for the deadline, cancellation, ordering and finalization guarantees.
- **Dashboard packaging** has a separate [release contract](../openspec/specs/release-automation/spec.md). Build a wheel from a clean source export of each candidate with `uv build --wheel` and run `python scripts/verify-wheel-assets.py` in each export. Prebuilt static files from a development checkout can mask a missing build step.

For each patch, retest the fork with that patch removed once upstream passes the relevant cases. Run the broader affected suites before release. A matching result on synthetic requests cannot establish provider acceptance or production recovery.

## Regression coverage

The bridge probes cover rejection of a proxy-generated response ID, a connection retiring before dispatch and duplicate output on an anchored follow-up. They check the submitted frames as well as the client response. The native tool probes include split text results, developer updates, mismatched calls and changed prefixes. Duplicate output on the wire alone does not establish duplicate tool execution.

The size probes lower the frame budget to 1 MiB and send a slightly larger history on both HTTP routes. They compare plain and encrypted summaries, with and without session affinity, and exercise a fourth available account. The standard budget is 14 MiB after headroom. The bridge checks the serialized payload before it can shorten an anchored request. A bypass alone can succeed. When quota runs out on this path, a safe retry must keep the complete input and exclude exhausted accounts. The suite also checks that an incomplete continuation and a malformed scheduled heartbeat cannot move to another account.


Forced HTTP probes cover both HTTP 429 and first-event quota rejection across six accounts. The key-scoped cases require exactly one usage reservation, success or exhaustion after four eligible accounts and no dispatch to the unassigned fifth account. Refusal cases cover response identifiers, partial turns, burst throttling and ambiguous transport failures.

### Codex quota recovery

When a reconnect loses an ID added by the proxy, the [native HTTP retry](../openspec/specs/responses-api-compat/spec.md#requirement-verified-same-owner-stale-anchor-replacement-remains-owner-bound) can still use that account. Test with one exhausted account and one eligible account, a closed bridge and a completed tool result. The replacement must send the verified history once without the stale ID. A real quota refusal still excludes its account.

The [handoff and failure requirements](../openspec/specs/responses-api-compat/spec.md#requirement-preserve-the-terminal-usage-refusal-across-attempts) cover native HTTP, public Responses and direct WebSocket turns. Exercise one spent owner, a healthy replacement, two spent accounts in each reset order and an unrelated denial. Include native root turn metadata and verify the next request retains it. A changed prefix or an unfinished tool exchange must remain protected.

For an app-server check, use disposable accounts, a loopback endpoint and default client retries. Run two turns. Include the first assistant message in a completed output item so the follow-up contains the full history. Check both the number of HTTP requests and which accounts received them. An early refusal should produce a typed 429 with the earliest known reset. A refusal after creation must end the stream without sending the turn again. Codex can report that late failure as a usage limit while omitting the reset in its notification. T3 may then need an exhausted usage snapshot to offer “Resume at reset.”

Run the snapshot contention tests separately on a disposable file-backed SQLite store. See the [local writer requirement](../openspec/specs/query-caching/spec.md#requirement-sqlite-snapshot-generation-writes-share-local-writer-admission).

## What survived the rebuild

The [October tree](https://github.com/imadtg/codex-lb/tree/8b56314d0) is still reachable through `fix/pre-rebuild-downstream-20261213`. Its 36 commits changed 193 files relative to the common base. The reconstruction omitted useful evidence, including all eleven new scripts and both guides. The old branch did not change AGENTS.md or .agents. Its historical change records remain accessible in the [old OpenSpec archive](https://github.com/imadtg/codex-lb/tree/8b56314d0/openspec/changes/archive).

- The two guides, ten original redacted evidence files, eleven scripts, scenario catalog and SQLite pressure fixture are back. See [replay experiments](continuity-replay-relaxations.md) for the new controlled trials and [capacity retries](capacity-retry.md) for the historical design.
- The [observability contract](../openspec/specs/proxy-runtime-observability/spec.md) covers bounded evidence. Failed selection and native projection emit decision categories. The recovered timeline reader understands additional historical events. This version does not emit the full historical candidate or mutation trail.
- The former SQLite writer readiness check and driver ownership work remain separate. The old probes used different transaction and cancellation paths. Validate them on disposable SQLite state before porting them. Do not infer writer health from an HTTP readiness check alone.
- The fork-only account summary endpoint remains retired. The hub switched to dashboard account discovery. The active replay contract also keeps strict history and file checks even where older experiments relaxed them.

### Reproduce without live accounts

Use an isolated checkout with disposable test state as described in AGENTS.md. Run the scripts as modules from the repository root. Keep artifacts private. Start with an empty artifact directory.

```sh
uv run --frozen python -m scripts.compare_continuity_process --checkout "$PWD" --artifact "${LAB:?set LAB to a disposable directory}/results" \
  --variant quota_bridge_healthy --variant quota_bridge_plain_prefix \
  --variant quota_bridge_commentary_tool --variant quota_bridge_commentary_tool_missing_output \
  --variant quota_bridge_visible_failure --variant quota_bridge_turn_state_changed_prefix
```

The healthy control should stay on its initial account. The complete, refused turns should move. Missing results, visible work and a changed prefix should prevent replay. For individual checks use `scripts.diagnose_continuity` on synthetic input and `scripts.continuity_timeline` on a private log export. Neither command proves dispatch safety. Use `scripts.probe_codex_reconnect` to exercise an installed client against a test endpoint. The paired Free-account experiment in the [replay guide](continuity-replay-relaxations.md) is a separate live test.

### Limits of recovery

A raw screenshot turn can issue a proxy token before a bridge exists. The proxy remembers the successful account within the API key and logical thread until the local index evicts it or the process exits. A fully repeated, verified tool result can include ID-bearing developer text without the annotations in the local Codex transcript. A changed call or missing result still blocks replay.

For an immediate quota failure after creation, the native route waits up to 50 ms for one more frame. A confirmed future reset replaces cached window hints on that response. Later stream failures cannot update HTTP headers. Check the app-server rate-limit update separately from the T3 interface. Never infer a reset time from an ownership error.
