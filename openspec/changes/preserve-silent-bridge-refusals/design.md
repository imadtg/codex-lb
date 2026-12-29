## Context

Seed 2002 traversed four accounts. The last refusal arrived after startup probing. A controlled delay reproduced the same change of status. Wire evidence showed a failure with a reset inside HTTP 200.

## Goals / Non-Goals

Keep an accurate HTTP status while the bridge can still decide it. A real first frame or a heartbeat ends the opportunity to change status. Keep forwarded reservation acknowledgement, forced HTTP, WebSocket and accepted work unchanged.

## Decisions

Use the existing admission signal and first-read task. The wait shares the absolute first heartbeat deadline with native Codex, bounded by the request budget. When the public wait consumes the heartbeat interval, flush a comment immediately. Keep native quota header disclosure independent. Model provider response latency separately from time until quota reopens.

## Risks / Trade-offs

A silent public bridge may deliver headers later. Check prompt acceptance, late failure, disabled heartbeats, cancellation and settlement. A committed error still needs a terminal event, even if a particular client loses that detail.
