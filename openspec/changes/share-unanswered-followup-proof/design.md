## Context

Upstream #1537 scoped developer exceptions to Responses Lite. Later #2816 kept ordinary developer messages inline to preserve chained instructions. The bridge still applied the Lite-shaped test to those newly inline instructions.

## Goals / Non-Goals

Recover successive ordinary follow-ups after refusal while preserving existing ownership, operation and settlement decisions. Leave direct HTTP, WebSocket, Lite catalogs and native-only context formats alone.

## Decisions

Use one backward scan on original items. Validate plain text before any ID stripping or omission. Only a validated native envelope can opt into native annotations. Omit validated updates solely from the context proof. Retain all user messages as evidence and use the untouched input for fingerprinting and normal wire projection.

## Risks / Trade-offs

An absent manifest cannot establish that no tools remain. A projected transcript can hide a boundary or binding. Require positive evidence before applying the rule and exercise rejection paths as well as successful resends.

## Local verification

Base `6c1832c83` with the in-progress verification harness. Seeds 235 and 1571867013 failed on the original public route in both pool and control. The first update order caused two 502s. The other caused a 502 and a duplicated answer. The candidate passed both orders on both routes, including the original account reopening. The challenge enumerates user and developer sequences up to five items against both proofs. Disabling the ordinary check alone caused a mismatch.

Across seeds 235, 1571867013, 12, 16, 3183 and 2002, all 16 executions with developer updates passed. A separate four-account case without updates (2002) expected an HTTP 429 and received HTTP 200 under load. In an isolated repeat it received the correct 429 and resumed. Adding a 2.25 second delay to the final provider refusal reproduced a committed stream carrying `response.failed`, `usage_limit_reached` and a reset. The original run did not record the stream body. Leave delivery timing separate from the replay proof.

The provider and clients in the route checks were synthetic. Focused tests also cover forced HTTP, direct WebSocket, Lite, changed prefixes, accepted work and tool settlement. No production state or client settings changed.
