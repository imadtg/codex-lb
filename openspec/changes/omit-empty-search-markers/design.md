## Goals

Measure whether a fixed reminder helps after web context loss, without asking the source account to summarize or encouraging unnecessary searches.

## Decisions

Use versioned PyPI source archive hashes as independently checkable facts. Compare matched continuations on the same receiver, randomizing order. Score exact answers, hosted calls, refusals and usage separately. Include a visible answer and an explicit instruction against new lookups. Prefer silent preservation where a reminder does not help.

Keep projection and authorization separate. An omission cannot prove settlement. No query, URL or untrusted content enters an instruction. Do not alter the canonical prefix or add an instruction to a healthy conversation.

## Risks

A reminder can trigger duplicate requests or compete with a user instruction. Limit wording and scope. Small live samples cannot certify every model or task.

## Result

No accuracy gain in 40 matched pairs. Leave the reminder in the experiment only. Remove empty completed markers after proof, keep public actions on native resends, and reject unknown or bound searches before generic omission.

The live probe measures receiver behavior on constructed continuations. The isolated tests separately exercise projection, dispatch and refusal on both HTTP routes, the bridge and direct WebSocket, including the subsequent WebSocket turn. See docs/continuity-lab.md for methods and counts.
