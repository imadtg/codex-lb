# Portable history verification

The reviewed baseline was the pending integration tree `9f65e0913` on downstream `1a8fa4a00` with upstream `834d27435`. The comparison used disposable SQLite databases, synthetic accounts and simulated upstream sockets. No service or production store was involved.

## October audit

Compared the 36 downstream commits through `8b56314d0` and the 29 cases in its continuity scenario inventory with the new implementation and tests. This was a source and coverage review. It did not rerun every historical provider experiment.

| Historical behavior | Current evidence and decision |
| --- | --- |
| Model compaction across builds, from `2a8730c24` | The previous integration returned a 502 on the first recovery request. The four-process regression verifies the original upstream branch, unanchored replacement, uncertain operation across restart and continuation on upstream. |
| Completed search history and encrypted reasoning, from `97c19343e` and `581de1ce5` | The search reproduction also returned a 502. Native replay now keeps completed query actions and paired client tool searches. Unrecognized shapes stay ineligible. The tests assert the wire input. |
| Model changes with new instructions | Plain developer text already moves into the instructions field. Tests verify its order there. Commentary alone previously allowed a new dispatch. The bridge now checks the final answer and user turn at the recorded instruction positions. |
| Tool calls, agent messages, namespaces and scheduled input | Native replay tests exercise paired tool results, commentary, encrypted agent deliveries, local declarations and malformed input. These tests do not prove provider acceptance of arbitrary ciphertext. |
| Quota and owner recovery | Shared probes cover pre-acceptance handoff, blocked retries after creation, early HTTP exhaustion and key scope. The additional tests exercise owner loss, file restrictions, operation persistence and raw transport fallback. Chained handoffs across three live accounts, every prewarm variation and exact timing of quota resets remain unverified. |
| Soft ownership, force probes and revoked credentials | The broader suite includes soft sticky selection, detached force-probe settlement and revoked-token behavior. No replacement account selector was added. |
| Older diagnostics and packaging | The current fork retains wheel packaging and transcript batching. The old failed-selection snapshots, SQLite holder instrumentation and fork-only account endpoint are outside the recovery path and were not restored. The hub had already moved to the dashboard account API. |

## Scope and constraints

Discovery considers only exact proper prefixes in completed internal branches. More than one matching branch, including matches across query chunks, is ambiguous. Existing pinned owners and explicitly anchored requests cannot use discovery. A branch provides no account, anchor or transcript. A validated recovery uses the ordinary eligible account pool and requires a durable operation record. Tests assert that an interrupted response produces no second outbound frame and keeps the same operation identity.

The historical mismatch count alone cannot distinguish a compacted branch from truly divergent input. This work does not establish that the 30 observed refusals had matching branches, or that live SQLite and connection timeouts have stopped.

## Local checks

The four build-switch phases passed. The shared suite passed 72 of 72 on downstream and 42 of 72 on upstream at `834d27435`. These are assertions against the same fixtures, including downstream-specific contracts. The broader selection passed 1,118 tests before the final model-switch changes. The final targeted run passed 204 overlapping tests including the model-transition and transport cases. Ruff and application type checks passed. The strict change validation passed. The canonical specification passed ordinary validation and produced the same 153 length warnings as before in strict mode.
