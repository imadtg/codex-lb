# One conversation across accounts

[Responses compatibility](../openspec/specs/responses-api-compat/spec.md) defines the contract. This guide explains the choices on the Codex HTTP path. The [lab](continuity-lab.md) covers reproduction and client setup.

## What happens on the next turn

1. **Choose an eligible account.** Respect the key's account scope, model and policy. An explicit model omission on a known account rules it out. Incomplete discovery can leave eligibility unknown. Prefer the working owner to keep its cache and context.
2. **Reuse the conversation.** A healthy bridge can send just the next input using the previous response ID. Retain enough history to check the next resend. Treat client-supplied anchors, files and active operations as ownership constraints. Never hand a foreign account the old response ID.
3. **Decide whether a switch is safe.** A definitive refusal before acceptance allows another eligible account if the history is portable. If an ID the proxy added went stale, first consider a verified resend on the original account. Losing an ID says nothing about that account's remaining usage.
4. **Prove the history.** Check the client's full prefix, or reconstruct an ordered history from recorded operations where supported. Only trim a verified overlap. Keep call IDs paired with their results. A plausible-looking transcript cannot override a failed native proof.
5. **Settle once.** Exclude an exhausted account from this attempt. Keep each account's deadline separate from the earliest confirmed return across the eligible pool. When a fresh turn was never accepted, its provisional owner can be retired only if the durable record still has no continuity evidence.

[The shared decision](../app/modules/proxy/replay_relocation.py) checks visibility, ownership and execution evidence before [assembling replay input](../app/modules/proxy/replay_safety.py). A lost connection after dispatch is ambiguous. A narrowly bounded recovery requires no observed execution, a one-shot recovery claim and duplicate-action protection. Once output is visible, the proxy cannot silently start a second copy. A new client turn is a separate decision.

## What should cross the boundary?

| Information | Policy and reason |
| --- | --- |
| User messages, answers, tool results | Keep exact content and order. An unmatched tool result is a reason to stop. Rerunning a tool could repeat a side effect. |
| Encrypted reasoning | Preserve it when accepted. On a qualifying ciphertext rejection the proxy can omit reasoning once. The model may need to rethink. |
| Encrypted compaction and validated collaboration | Preserve the encrypted material. It can be the only copy of a user fact or a delivered message. Never discard a summary just to get a successful response. |
| Completed public searches, page opens and page matches | Keep validated actions, queries, URLs and visible findings. Remove old response item IDs. The action log is not a saved page. |
| Incomplete search, unknown fields, file references | The current validator declines these. An unknown field is not necessarily dangerous, but it has not been shown disposable. A bound file may require its original account. |
| Quota and retries | Attempt another eligible account on safe rejection. A usage deadline for one accepted failure does not establish that every account is spent. Local cooldowns and missing model access are distinct failures. |

The [December experiments](continuity-replay-relaxations.md) used small controlled samples. Original and replacement accounts recovered all eight test secrets kept only in compaction. In the private-code reasoning control the same account agreed on 11 of 12 starts and no cross-account arm produced a valid code. This measures observed recall. It does not establish what the provider decrypted.

## When a lookup is missing

A native full resend can omit an empty, completed search marker with no action field. The generic full-resend path already omits completed hosted actions. Both require validated records. The proxy adds no prompt and never asks the source account for a summary. [Matched trials](continuity-lab.md#does-a-reminder-help) found no accuracy gain from a reminder.

## The next search experiment

The [search observations](continuity-lab.md#search-handoff) suggest that preserving a query and preserving its answer are different jobs. Test the following before relaxing the validator.

- Use a stable public page with randomized facts and a versioned copy that changes between turns. Verify the source text independently. Ask separately about the old fact and the current fact.
- Randomize same-account and cross-account continuations. Compare the complete action log, the same log minus one candidate metadata field, the visible answer alone, and an explicit short finding with source URL and retrieval time. Hold the user request and tool budget fixed. First disable new searches, then allow one fresh lookup.
- Score exact recall, correct attribution, fresh lookups, unsupported claims and duplicate actions separately. A failed same-account control makes that test inconclusive. Include file-bound, unfinished and mismatched actions as negative controls.
- Only relax a named field with evidence that removing it preserves the answer and ownership checks. For important research, prefer a client-authored note at a completed tool boundary containing the verified finding, source, remaining question and whether a fresh lookup is appropriate. The proxy must never invent that note.

This is a proposed experiment. The current implementation neither rewrites unknown actions nor saves page contents.
