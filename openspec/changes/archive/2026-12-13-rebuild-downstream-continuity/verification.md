# Downstream verification

The candidate starts from upstream `26dfc8607`. The historical downstream comparison is `8b56314d0`. The patch covers native Codex HTTP continuity, transcript batching, and packaging the dashboard when installing from Git. The account-management route from the earlier fork is unnecessary for dashboard clients. Upstream owns direct WebSocket replay, forced HTTP behavior, migrations and SQLite startup. There is no fork-only migration.

## Evidence

- The HTTP regression for a shorter local summary failed against the previous downstream and upstream builds for both conflict and unavailable-owner selections. It passed on the candidate with and without an echoed turn token. Ordinary truncation, an orphan tool result, an explicit anchor and file input did not trigger fresh selection.
- Public HTTP quota tests verify owner exclusion, complete input, a follow-up on the replacement, and no replacement after acceptance. The scoped durable lookup test exercises an explicit response, an unknown ID, a different key and a different thread.
- The replay, batching and durable-session run passed 807 cases. A further routing run passed 162 cases, including native HTTP, /v1, forced HTTP, direct WebSocket, keyed health, operation fences and stale-anchor cleanup. Another 308 replay and compatibility cases passed. The final focused run passed all 35 cases after additional metadata controls.
- Separate proxy processes used synthetic accounts, a local provider and disposable SQLite stores. A five-turn sequence continued across three accounts. A rejected replacement permitted a subsequent client retry. Accepted or ambiguous replacement failures did not move to a third account. Changed history, missing output and unsupported encrypted commentary did not move accounts.
- Three process restart tests alternated the candidate and this upstream build against the same disposable store. One continued from upstream to the candidate. Two continued from the candidate to upstream with an explicit turn token, including model compaction and encrypted agent input.
- A disposable database created by the old downstream migration CLI upgraded to `20261212_070000_add_read_snapshots`. Migration policy passed and the schema check found no drift. This exercised a newly created schema without production data. There is no promise of a downgrade to the old fork after the upstream migrations.
- Scoped Ruff and ty checks passed. All changed OpenSpec proposals passed strict validation. The ordinary canonical check passed all 67 capabilities. The strict run reported the same 621 long-requirement warnings in 59 capabilities as the unmodified upstream archive.

## Limits

The process probes use synthetic traffic. They cannot establish whether a remote provider will accept a specific encrypted item. The local summary detector depends on the known Codex introduction. A different introduction falls back to ordinary ownership checks. Hosted CI, Nix, production-data migration and live acceptance were outside this run.
