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

The [handoff and failure requirements](../openspec/specs/responses-api-compat/spec.md#requirement-preserve-the-terminal-usage-refusal-across-attempts) cover native HTTP, public Responses and direct WebSocket turns. Exercise one spent owner, a healthy replacement, two spent accounts in each reset order and an unrelated denial. Include native root turn metadata and verify the next request retains it. A changed prefix or an unfinished tool exchange must remain protected.

For an app-server check, use disposable accounts, a loopback endpoint and default client retries. Run two turns. Include the first assistant message in a completed output item so the follow-up contains the full history. Check both the number of HTTP requests and which accounts received them. An early refusal should produce a typed 429 with the earliest known reset. A refusal after creation must end the stream without sending the turn again. Codex can report that late failure as a usage limit while omitting the reset in its notification. T3 may then need an exhausted usage snapshot to offer “Resume at reset.”

Run the snapshot contention tests separately on a disposable file-backed SQLite store. See the [local writer requirement](../openspec/specs/query-caching/spec.md#requirement-sqlite-snapshot-generation-writes-share-local-writer-admission).
